"""SYN-CLAIM-02. Local delayed writers must not touch a later claim."""

from hashlib import sha256
import hmac
from pathlib import Path
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

FOLDER = Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"
sys.path.insert(0, str(FOLDER))
from gwwb_world import create
from gwwb_world.board import Board, BoardError, ReservationConflict
from gwwb_world.visit import encode_visit

SOURCE = "synthetic"
OWNER = "a" * 32
JOB = (12, "npc", 1, 1)


def payload():
    item = dict(local_id=2, model_id=7, x=1, y=4, z=0, plane=None, dialogue_ref=None)
    return encode_visit(JOB, SOURCE, 0, [dict(t_ms=0, observations=[item])])


def settle(controller):
    while controller.request:
        controller.request[1].exception(timeout=10)
        controller._poll()
    controller.tick()


class ClaimGenerationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "plan.json").write_bytes((FOLDER / "plan.example.json").read_bytes())
        self.marker = self.root / SOURCE / "12-npc-1-1.claim"
        self.board = Board(self.root, OWNER, SOURCE)

    def test_controller_reopens_before_delayed_release(self):
        def reopen():
            controller = create(self.root / "profile").controller
            self.addCleanup(controller.close)
            settle(controller)
            return controller

        old = reopen()
        old.command("claim", JOB)
        settle(old)
        self.assertEqual(old.jobs[JOB], "mine")
        started, resume = Event(), Event()
        release = Board.release

        def delayed(*args, **kwargs):
            started.set()
            if not resume.wait(10):
                raise TimeoutError("Release was never resumed")
            return release(*args, **kwargs)

        try:
            with patch.object(Board, "release", delayed):
                old.command("release", JOB)
                self.assertTrue(started.wait(5))
            future = old.request[1]
            old.close()
            current = reopen()
            for action, state in (("release", "open"), ("claim", "mine")):
                current.command(action, JOB)
                settle(current)
                self.assertEqual(current.jobs[JOB], state)
            current.command("start", JOB)
            current.tick()
            self.assertEqual(current.active, JOB)
        finally:
            resume.set()
        self.assertIsInstance(future.exception(timeout=10), ReservationConflict)
        self.assertEqual(Board(current.root, current.owner, SOURCE).statuses()[JOB], "mine")
        current.command("stop")
        settle(current)
        self.assertEqual(current.jobs[JOB], "submitted")
        self.assertEqual(current.conflicts, 0)

    def test_same_profile_different_generation_rejects_stale_writers(self):
        first = self.board.claim(JOB)
        self.assertEqual(first, self.board.claim(JOB))
        old = Board(self.root, OWNER, SOURCE, expected=first)
        old.release(JOB)
        second = self.board.claim(JOB)
        self.assertNotEqual(first, second)
        self.assertEqual(self.board.snapshot()[1], {JOB: second})
        self.assertNotIn(OWNER.encode(), self.marker.read_bytes())
        current = Board(self.root, OWNER, SOURCE, expected=second)
        for stale in (old, Board(self.root, OWNER, SOURCE, expected=None)):
            with self.assertRaises(ReservationConflict):
                stale.release(JOB)
            with self.assertRaises(ReservationConflict):
                stale.submit(JOB, payload())
            self.assertFalse(self.marker.with_suffix(".json").exists())
            self.assertEqual(current.snapshot()[1], {JOB: second})
        current.submit(JOB, payload())
        current.submit(JOB, payload())
        with self.assertRaises(ReservationConflict):
            old.submit(JOB, payload())
        jobs, generations = current.snapshot()
        self.assertEqual(jobs[JOB], "submitted")
        self.assertEqual(generations, {JOB: second})

    def test_pending_restart_keeps_original_generation(self):
        home = self.root / "profile"
        controller = create(home).controller
        self.addCleanup(controller.close)
        settle(controller)
        controller.command("claim", JOB)
        settle(controller)
        controller.command("start", JOB)
        controller.tick()
        with patch.object(Board, "submit", side_effect=OSError("unavailable")):
            controller.command("stop")
            settle(controller)
        self.assertEqual(controller.pending, JOB)
        controller.close()
        current = Board(controller.root, controller.owner, SOURCE)
        current.release(JOB)
        second = current.claim(JOB)
        reopened = create(home).controller
        self.addCleanup(reopened.close)
        settle(reopened)
        reopened.command("retry")
        settle(reopened)
        self.assertEqual(reopened.conflicts, 1)
        self.assertEqual(current.snapshot()[1], {JOB: second})
        self.assertEqual(current.statuses()[JOB], "mine")

    def test_legacy_marker_read_only_migration_and_other_profile(self):
        self.marker.parent.mkdir()
        raw = hmac.new(bytes.fromhex(OWNER), b"synthetic/12-npc-1-1", sha256).hexdigest().encode()
        self.marker.write_bytes(raw)
        generation = self.board.claim(JOB)
        self.assertEqual(self.marker.read_bytes(), raw)
        self.assertEqual(self.board.snapshot()[1], {JOB: generation})
        stranger = Board(self.root, "b" * 32, SOURCE, expected=generation)
        self.assertEqual(stranger.snapshot()[0][JOB], "busy")
        self.assertEqual(stranger.snapshot()[1], {})
        with self.assertRaises(BoardError):
            stranger.release(JOB)
        legacy = Board(self.root, OWNER, SOURCE, expected=generation)
        legacy.release(JOB)
        self.assertNotEqual(self.board.claim(JOB), generation)
        with self.assertRaises(ReservationConflict):
            legacy.release(JOB)
        self.assertEqual(self.board.statuses()[JOB], "mine")

    def test_malformed_expected_never_exposes_user_input(self):
        for invalid in ("PRIVATE", "A"*64, "a"*63, 1, True):
            with self.assertRaises(BoardError) as caught:
                Board(self.root, OWNER, SOURCE, expected=invalid)
            self.assertNotIn("PRIVATE", str(caught.exception))
