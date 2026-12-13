"""SYN-D-01. Regression scenarios for mixed maps, rotation, restart and uncertain endings."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/py4gw/WorldBuilder"))
from gwwb_world.atlas import build_board
from gwwb_world.board import Board, BoardError
from gwwb_world.controller import Controller
from gwwb_world.provider import Synthetic
from gwwb_world.recovery import Journal, recover
from gwwb_world.segments import inspect_visit, manifest

JOB = (12, "npc", 1, 1)
OWNER = "a" * 32


def settle(c):
    if c.request:
        c.request[1].exception(15)
    c.tick()


def sample(t):
    return dict(observations=Synthetic().sample("npc"), t_ms=t, quests=None, dialogue=None)


class HostDouble(Synthetic):
    source = "py4gw-reforged"
    current = (12, 500)
    def map_names(self, ids):
        return {}

    def location(self):
        return self.current


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.local = self.root / "private"
        self.local.mkdir()
        self.t = 0
        key = dict(zip(("map_id", "category", "context", "slot"), JOB))
        (self.root / "plan.json").write_text(json.dumps(dict(version=1, jobs=[key])))

    def start(self, host=None, *, resume=False):
        c = Controller(host or Synthetic(), self.local, self.root, OWNER, clock=lambda: self.t)
        self.addCleanup(c.close)
        settle(c)
        if not resume:
            c.command("claim", JOB)
            settle(c)
            c.command("start", JOB)
            c.tick()
        return c

    def test_map_or_timer_changes_inside_read_then_queued_stop(self):
        for changed in ((13, 600), (12, 1), (12, None), (None, None)):
            with self.subTest(changed=changed):
                self.t = 0
                host = HostDouble()
                c = self.start(host)
                self.assertEqual(c.count, 1)
                def switch(category):
                    host.current = changed
                    return [dict(sample(0)["observations"][0], x=999)]
                host.sample = switch
                self.t = 0.5
                c.tick()
                c.command("stop")
                self.assertIsNone(c.active)
                self.assertIsNone(c.request)
                self.assertFalse(list((self.root / host.source).glob("*.json")))
                for path in (self.local / "partial").glob("*.json"):
                    record = inspect_visit(path.read_bytes(), path.parent, JOB, host.source,
                                           collect=True, allow_partial=True)
                    self.assertEqual(record["samples"], [sample(0)])
                c.close()
        self.assertEqual(len(list((self.local / "partial").glob("*.json"))), 4)

    def test_confirmed_deposit_survives_locked_sidecar(self):
        c = self.start()
        c.command("stop")
        original = Path.unlink
        def locked(path, *args, **kwargs):
            if path.suffix == ".reservation":
                raise PermissionError()
            return original(path, *args, **kwargs)
        with patch.object(Path, "unlink", locked):
            settle(c)
        self.assertIsNone(c.pending)
        self.assertEqual(c.jobs[JOB], "submitted")
        self.assertIn("résiduels", c.message)
        self.assertEqual(len(list((self.local / "archive").glob("*.json"))), 1)
        c.close()
        self.assertIsNone(self.start(resume=True).pending)

    def test_segment_transfer_resume_and_replay(self):
        c = self.start()
        with patch("gwwb_world.controller.SAMPLE_BUDGET", 260):
            for i in range(1, 5):
                self.t = i / 2
                c.tick()
        self.assertEqual(c.state()["samples"], 5)
        self.assertGreater(c.state()["segment"], 1)
        with patch.object(Board, "submit", side_effect=OSError("offline")):
            c.command("stop")
            settle(c)
        self.assertEqual(c.pending, JOB)
        c.close()
        c = self.start(resume=True)
        c.command("retry")
        settle(c)
        self.assertEqual(c.jobs[JOB], "submitted")
        path, = (self.root / c.source).glob("*.json")
        raw = path.read_bytes()
        record = inspect_visit(raw, path.parent, JOB, c.source, collect=True)
        self.assertEqual(record["samples"], [sample(i*500) for i in range(5)])
        self.assertEqual(record["status"], "complete")
        self.assertEqual(len(record["segments"]), 5)
        archived, = (self.local / "archive").glob("*.json")
        self.assertEqual(archived.read_bytes(), raw)
        self.assertEqual(inspect_visit(raw, archived.parent, collect=True), record)
        self.assertEqual(list((self.local / "journal").glob("*.gws")), [])
        self.assertEqual(list((self.local / "pending").glob("*.gws")), [])
        result = build_board(self.root, c.source, self.local / "Atlas.html")
        self.assertEqual(result["quality"]["totals"]["observations"], 5)
        for keys in [record["segments"][1:], list(reversed(record["segments"]))]:
            wrong = manifest(JOB, c.source, record["session"], record["duration_ms"], keys, "complete")
            with self.assertRaises(ValueError):
                inspect_visit(wrong, path.parent)
        chunk = path.parent / (record["segments"][0] + ".gws")
        data = chunk.read_bytes()
        chunk.write_bytes(data[:-1])
        self.assertEqual(Board(self.root, OWNER, c.source).snapshot()[0][JOB], "damaged")
        with self.assertRaises(ValueError):
            build_board(self.root, c.source, self.local / "invalid.html")
        chunk.unlink()
        with self.assertRaises(ValueError):
            inspect_visit(raw, path.parent)

    def test_partial_cannot_be_submitted_even_after_rename(self):
        c = self.start()
        c.close()
        p, = (self.local / "partial").glob("*.json")
        data = p.read_bytes()
        board = Board(self.root, OWNER, "synthetic", segments=p.parent)
        for raw in (data, data.replace(b"partial", b"complete")):
            with self.assertRaises(BoardError):
                board.submit(JOB, raw)
        path = self.root / "synthetic" / "12-npc-1-1.json"
        path.write_bytes(data)
        self.assertEqual(board.snapshot()[0][JOB], "damaged")
        with self.assertRaises(ValueError):
            build_board(self.root, "synthetic", self.local / "partial.html")

    def test_rotation_crash_then_truncated_journal(self):
        j = Journal(self.local, JOB, "synthetic")
        j.append(sample(0), 0)
        j.rotate([sample(0)])
        j.append(sample(500), 0)
        j.close()
        j.path.write_bytes(j.path.read_bytes().splitlines(keepends=True)[0])
        self.assertEqual(recover(self.local, "synthetic"), (1, 0))
        p, = (self.local / "partial").glob("*.json")
        recovered = inspect_visit(p.read_bytes(), p.parent, allow_partial=True, collect=True)
        self.assertEqual(recovered["status"], "partial")
        self.assertEqual(recovered["samples"], [sample(0)])

    def test_interrupted_header_switch_keeps_old_journal(self):
        j = Journal(self.local, JOB, "synthetic")
        j.append(sample(0), 0)
        with patch("gwwb_world.recovery.os.replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                j.rotate([sample(0)])
        self.assertEqual(recover(self.local, "synthetic"), (1, 0))
        p, = (self.local / "partial").glob("*.json")
        record = inspect_visit(p.read_bytes(), p.parent, allow_partial=True, collect=True)
        self.assertEqual(record["samples"], [sample(0)])
        self.assertEqual(record["status"], "partial")

    def test_empty_prefix_cannot_prove_no_observations(self):
        j = Journal(self.local, JOB, "synthetic")
        j.append(dict(sample(0), observations=[]), 0)
        j.append(sample(500), 0)
        j.close()
        prefix = b"".join(j.path.read_bytes().splitlines(keepends=True)[:2])
        j.path.write_bytes(prefix)
        self.assertEqual(recover(self.local, "synthetic"), (0, 1))
        saved, = j.path.parent.glob("*.damaged")
        self.assertEqual(saved.read_bytes(), prefix)
        self.assertFalse(list(self.local.rglob("*.json")))

    def test_context_only_retained_separately_and_empty_tail_flagged(self):
        j = Journal(self.local, JOB, "synthetic")
        j.append(dict(sample(0), observations=[], quests=[dict(id=11, state="active")]), 0)
        j.close()
        self.assertEqual(recover(self.local, "synthetic"), (0, 0))
        self.assertTrue(j.path.with_suffix(".context").is_file())
        lost = Journal(self.local, JOB, "synthetic")
        lost.append(sample(0), 0)
        lost.close()
        lost.path.write_bytes(lost.path.read_bytes().splitlines(keepends=True)[0])
        self.assertEqual(recover(self.local, "synthetic"), (0, 1))
        self.assertTrue(list((self.local / "journal").glob("*.damaged")))
        self.assertFalse(list(self.local.rglob("*.json")))

    def test_pending_generation_cannot_follow_reclaim(self):
        c = self.start()
        with patch.object(Board, "submit", side_effect=OSError("offline")):
            c.command("stop")
            settle(c)
        c.close()
        board = Board(self.root, OWNER, "synthetic")
        board.release(JOB)
        board.claim(JOB)
        c = self.start(resume=True)
        c.command("retry")
        settle(c)
        self.assertEqual(c.conflicts, 1)
        self.assertEqual(board.statuses()[JOB], "mine")
        self.assertFalse(list((self.root / "synthetic").glob("*.json")))


if __name__ == "__main__":
    unittest.main()
