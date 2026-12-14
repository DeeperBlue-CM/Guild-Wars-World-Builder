"""SYN-RECOVERY-01-v1. Only synthetic visits and temporary local directories."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch

FOLDER = Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"
sys.path.insert(0, str(FOLDER))
from gwwb_world import create
from gwwb_world.board import Board
from gwwb_world.controller import SessionBusy
from gwwb_world.provider import Synthetic
from gwwb_world.recovery import Journal
from gwwb_world.visit import encode_visit, save_visit
from gwwb_world.segments import inspect_visit

JOB = (12, "npc", 1, 1)
NEXT = (15, "npc", 1, 1)


def sample(t):
    return dict(t_ms=t, observations=Synthetic().sample("npc"), quests=None, dialogue=None)


def settle(controller):
    if controller.request:
        controller.request[1].exception(timeout=10)
    controller.tick()


def begin(controller):
    # SYN-RECOVERY-01-v1 deliberately exercises the one-entity v2/v3 writer.
    # The v4 journal, including interrupted writes, is exercised in test_delta.
    controller.provider = Synthetic()
    controller.clock = lambda: 10.0
    settle(controller)
    controller.command("claim", JOB)
    settle(controller)
    controller.command("start", JOB)
    controller.tick()
    assert controller.count == 1


def child(home):
    active = create(home).controller
    begin(active)
    active.clock = lambda: 10.5
    active.tick()
    assert active.count == 2
    (home / "ready").touch()
    sys.stdin.buffer.read(1)  # Parent kills this process while a visit is in progress.


class RecoveryTests(unittest.TestCase):
    def assert_partial(self, path, frames):
        data = path.read_bytes()
        self.assertEqual(path.stem, sha256(data).hexdigest())
        with self.assertRaises(ValueError):
            inspect_visit(data, path.parent, JOB, "synthetic")
        restored = inspect_visit(data, path.parent, JOB, "synthetic", collect=True, allow_partial=True)
        self.assertEqual(restored["status"], "partial")
        self.assertEqual(restored["duration_ms"], frames[-1]["t_ms"])
        self.assertEqual(restored["samples"], frames)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def controller(self):
        controller = create(self.home).controller
        self.addCleanup(controller.close)
        settle(controller)
        return controller

    def test_capacity_interrupt_preserves_last_good_sample_and_explains_reason(self):
        controller = self.controller()
        begin(controller)
        state = controller.state()
        self.assertEqual(state["sample_bytes"], controller.size)
        self.assertEqual(state["sample_budget"], 16 * 1024 * 1024 - 512)
        controller.clock = lambda: 10.5
        with patch("gwwb_world.controller.SAMPLE_BUDGET", controller.size):
            controller.tick()
        self.assertIn("Limite de taille", controller.message)
        self.assertIn("Partiel conservé", controller.message)
        self.assertEqual(controller.jobs[JOB], "mine")
        self.assertIsNone(controller.request)
        partial, = (controller.directory / "partial").glob("*.json")
        self.assert_partial(partial, [sample(0)])

    def test_killed_writer_releases_lock_and_recovers_once_without_submission(self):
        command = [sys.executable, "-B", str(Path(__file__).resolve()), "--child", str(self.home)]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as writer:
            try:
                deadline = time.monotonic() + 10
                while not (self.home / "ready").exists():
                    self.assertIsNone(writer.poll())
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.02)
                journal, = self.home.rglob("*.jsonl")
                data = journal.read_bytes()
                self.assertEqual(len(data.splitlines()), 3)
                with self.assertRaises(SessionBusy):
                    create(self.home)
                self.assertEqual(journal.read_bytes(), data)
                self.assertFalse(list(self.home.glob("visits/*/*/partial/*.json")))
            finally:
                if writer.poll() is None:
                    writer.kill()
                writer.wait(timeout=10)
        self.assertNotEqual(writer.returncode, 0)
        restored = self.controller()
        self.assertEqual(restored.state()["recovered"], 1)
        self.assertEqual(restored.jobs[JOB], "mine")
        self.assertIsNone(restored.pending)
        self.assertFalse(journal.exists())
        partial, = (restored.directory / "partial").glob("*.json")
        self.assert_partial(partial, [sample(0), sample(500)])
        self.assertFalse(list((restored.root / "synthetic").glob("*.json")))
        restored.close()
        self.assertEqual(self.controller().recovered, 0)

    def test_torn_or_modified_tail_never_splices_valid_lines_after_damage(self):
        c = self.controller()
        c.close()
        raws = []
        for mode in ("truncated", "modified", "reordered", "header"):
            journal = Journal(c.directory, JOB, "synthetic")
            for t in (0, 500, 1000):
                journal.append(sample(t), 0)
            journal.close()
            header, first, second, third = journal.path.read_bytes().splitlines(keepends=True)
            raw = {
                "truncated": header + first + second[:-2],
                "modified": header + first + second.replace(b"12.25", b"42.25") + third,
                "reordered": header + first + third + second,
                "header": b"{}\n" + first,
            }[mode]
            journal.path.write_bytes(raw)
            raws.append(raw)
        restored = self.controller()
        self.assertEqual(restored.damaged_journals, 4)
        self.assertEqual(restored.recovered, 3)
        self.assertCountEqual([p.read_bytes() for p in (c.directory / "journal").glob("*.damaged")], raws)
        partials = list((c.directory / "partial").glob("*.json"))
        self.assertEqual(len(partials), 3)  # Distinct sessions, same intact prefix.
        for partial in partials:
            self.assert_partial(partial, [sample(0)])
        self.assertIsNone(restored.pending)

    def test_recovery_disk_failure_preserves_journal_and_releases_lock(self):
        c = self.controller()
        c.close()
        journal = Journal(c.directory, JOB, "synthetic")
        journal.append(dict(sample(0), observations=[]), 0)
        journal.append(sample(500), 0)
        journal.close()
        raw = journal.path.read_bytes()
        with patch("gwwb_world.recovery.save_visit", side_effect=ValueError("disk full")):
            with self.assertRaises(ValueError):
                create(self.home)
        self.assertEqual(journal.path.read_bytes(), raw)
        self.assertEqual(self.controller().recovered, 1)
        partial, = (c.directory / "partial").glob("*.json")
        self.assert_partial(partial, [dict(sample(0), observations=[]), sample(500)])

    def test_journal_never_persists_unverified_fields_or_empty_visit(self):
        c = self.controller()
        c.close()
        journal = Journal(c.directory, JOB, "synthetic")
        journal.append(dict(sample(0), observations=[]), 0)
        invalid = sample(500)
        invalid["observations"][0]["name"] = "PRIVATE_SEED"
        with self.assertRaises(ValueError):
            journal.append(invalid, 0)
        journal.close()
        self.assertNotIn(b"PRIVATE_SEED", journal.path.read_bytes())
        self.assertEqual(self.controller().recovered, 0)
        self.assertFalse(list(c.directory.rglob("*.json")))

    def test_stop_local_save_failure_retried_on_disable_before_next_tick(self):
        c = self.controller()
        begin(c)
        with patch("gwwb_world.controller.save_visit", side_effect=ValueError("disk full")):
            c.command("stop")
            self.assertTrue(c.error)
            self.assertIsNone(c.request)
            with self.assertRaises(ValueError):
                c.close()
            with self.assertRaises(SessionBusy):
                create(self.home)
        expected = c.payload
        c.close()
        restored = self.controller()
        self.assertEqual(restored.payload, expected)
        self.assertEqual(restored.pending, JOB)
        self.assertEqual(restored.recovered, 0)
        restored.command("retry")
        settle(restored)
        self.assertEqual(restored.jobs[JOB], "submitted")

    def test_failed_worker_before_next_tick_preserves_pending(self):
        c = self.controller()
        begin(c)
        with patch.object(Board, "submit", side_effect=OSError("offline")):
            c.command("stop")
            self.assertIsInstance(c.request[1].exception(10), OSError)
            c.close()
        self.assertEqual(self.controller().pending, JOB)

    def test_widget_retains_controller_when_disable_cannot_save(self):
        spec = importlib.util.spec_from_file_location("recovery_widget", FOLDER / "GWWB.py")
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        with patch.dict(os.environ, LOCALAPPDATA=str(self.home)), patch.dict(sys.modules):
            entry.on_enable()
            world = entry._app
            app = world.open_legacy()
            c = app.controller
            self.addCleanup(c.close)
            begin(c)
            with patch.object(sys.modules["_gwwb_world.controller"], "save_visit",
                              side_effect=ValueError("PRIVATE_SEED")):
                c.command("stop")
                entry.on_disable()
                self.assertIs(entry._app, world)
                self.assertTrue(app.snapshot["error"])
                self.assertNotIn("PRIVATE_SEED", app.snapshot["message"])
                self.assertEqual(app.snapshot["pending"], JOB)
            entry.on_enable()
            self.assertIs(entry._app, world)
            self.assertIs(world.legacy, app)
            entry.on_disable()
            self.assertIsNone(entry._app)
            restored = create(self.home / "GWWB").controller
            self.addCleanup(restored.close)
            settle(restored)
            self.assertEqual(restored.pending, JOB)

    def test_journal_sync_failure_interrupts_and_never_queues_submission(self):
        c = self.controller()
        begin(c)
        c.clock = lambda: 10.5
        with patch("gwwb_world.recovery.os.fsync", side_effect=OSError("disk full")):
            with self.assertRaises(ValueError):
                c.tick()
        self.assertTrue(c.partial)
        self.assertIsNone(c.active)
        self.assertIsNone(c.request)
        self.assertTrue(c.journal.path.is_file())
        c.command("retry")
        self.assertIsNone(c.pending)
        partial, = (c.directory / "partial").glob("*.json")
        self.assert_partial(partial, [sample(0), sample(500)])
        self.assertFalse(list((c.root / "synthetic").glob("*.json")))
        self.assertFalse(list((c.directory / "journal").glob("*.jsonl")))

    def test_close_does_not_wait_for_submission_or_let_worker_modify_local_queue(self):
        c = self.controller()
        begin(c)
        started, release = Event(), Event()
        submit = Board.submit

        def delayed(*args):
            started.set()
            self.assertTrue(release.wait(10))
            return submit(*args)

        with ThreadPoolExecutor(1) as pool, patch.object(Board, "submit", delayed):
            try:
                c.command("stop")
                self.assertTrue(started.wait(5))
                pool.submit(c.close).result(timeout=2)
                restored = self.controller()
                self.assertEqual(restored.pending, JOB)
            finally:
                release.set()
            c.request[1].result(timeout=5)
        self.assertTrue(restored.pending_path.is_file())
        restored.command("retry")
        settle(restored)
        self.assertIsNone(restored.pending)
        self.assertEqual(restored.jobs[JOB], "submitted")
        self.assertFalse(list((c.directory / "pending").glob("*.json")))

    def test_local_twins_excluded_and_existing_conflict_preserved_without_blocking(self):
        c = self.controller()
        begin(c)
        with self.assertRaises(SessionBusy):
            create(self.home)
        c.command("stop")
        settle(c)
        c.close()
        submitted, = (c.root / "synthetic").glob("*.json")
        original = submitted.read_bytes()
        competing = encode_visit(JOB, "synthetic", 500, [sample(0), sample(500)])
        save_visit(c.directory / "pending", competing)
        restored = self.controller()
        restored.command("retry")
        settle(restored)
        self.assertEqual(restored.conflicts, 1)
        self.assertTrue(restored.error)
        self.assertIsNone(restored.pending)
        self.assertEqual(submitted.read_bytes(), original)
        conflict, = (c.directory / "conflicts").glob("*.json")
        self.assertEqual(conflict.read_bytes(), competing)
        restored.command("claim", NEXT)
        settle(restored)
        self.assertEqual(restored.jobs[NEXT], "mine")
        restored.close()
        self.assertEqual(self.controller().conflicts, 1)

    def test_corrupt_pending_does_not_hide_intact_visit_or_block_other_jobs(self):
        c = self.controller()
        begin(c)
        c.command("stop")
        settle(c)
        c.close()
        pending = c.directory / "pending"
        raw = encode_visit(JOB, "synthetic", 0, [sample(0)])
        save_visit(pending, raw)
        corrupt = pending / ("0"*64 + ".json")
        corrupt.write_bytes(b"PRIVATE_SEED")
        wrong = encode_visit(NEXT, "py4gw-reforged", 0, [sample(0)])
        wrong_path = save_visit(pending, wrong)
        restored = self.controller()
        self.assertEqual(restored.state()["damaged_pending"], 2)
        self.assertNotIn("PRIVATE_SEED", restored.message)
        self.assertEqual(restored.pending, JOB)
        restored.command("retry")
        settle(restored)
        self.assertIsNone(restored.pending)
        self.assertEqual(restored.state()["damaged_pending"], 2)
        self.assertEqual(corrupt.read_bytes(), b"PRIVATE_SEED")
        self.assertEqual(wrong_path.read_bytes(), wrong)
        restored.command("claim", NEXT)
        settle(restored)
        self.assertEqual(restored.jobs[NEXT], "mine")

    def test_lost_reservation_is_separate_from_transient_outage(self):
        c = self.controller()
        begin(c)
        Board(c.root, c.owner, "synthetic").release(JOB)
        c.command("stop")
        settle(c)
        self.assertIsNone(c.pending)
        self.assertEqual(c.conflicts, 1)
        self.assertEqual(c.jobs[JOB], "open")
        self.assertFalse(list((c.root / "synthetic").glob("*.json")))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(Path(sys.argv[2]))
    else:
        unittest.main()
