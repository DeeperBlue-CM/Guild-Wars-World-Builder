"""SYN-BOARD-03. Isolate a corrupted file, keep plan validation strict."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

FOLDER = Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"
sys.path.insert(0, str(FOLDER))
from gwwb_world import create
from gwwb_world.board import Board, BoardError

SOURCE = "synthetic"
OWNER = "a" * 32
GOOD = (12, "npc", 1, 1)
BAD = (13, "gadget", 2, 3)


def settle(controller):
    if controller.request:
        controller.request[1].exception(timeout=10)
    controller.tick()


class BoardIsolationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = self.root / "plan.json"
        self.plan.write_bytes((FOLDER / "plan.example.json").read_bytes())
        self.folder = self.root / SOURCE
        self.folder.mkdir()
        self.bad = self.folder / "13-gadget-2-3.json"
        self.board = Board(self.root, OWNER, SOURCE)

    def test_isolate_failed_read_then_recover(self):
        first = self.board.claim(GOOD)
        other = self.board.claim(BAD)
        with patch.object(self.board, "_visit", side_effect=OSError("PRIVATE")):
            self.bad.write_bytes(b"PRIVATE")
            jobs, generations = self.board.snapshot()
            self.assertEqual(len(jobs), 5)
            self.assertEqual(jobs[BAD], "damaged")
            self.assertEqual(jobs[GOOD], "mine")
            self.assertEqual(generations, {GOOD: first})
            self.assertNotIn("PRIVATE", str(jobs))
            self.assertEqual(self.bad.read_bytes(), b"PRIVATE")
        for operation in (self.board.claim, self.board.release):
            with self.assertRaises(BoardError):
                operation(BAD)
        self.bad.unlink()
        self.assertEqual(self.board.snapshot()[1], {GOOD: first, BAD: other})

    def test_invalid_claim_never_becomes_an_open_job(self):
        path = self.bad.with_suffix(".claim")
        for malformed in (b"", b"bad", b"v2:" + b"A"*32 + b":" + b"a"*64, b"a"*101):
            path.write_bytes(malformed)
            jobs, generations = self.board.snapshot()
            self.assertEqual(jobs[BAD], "damaged")
            self.assertEqual(generations, {})
            self.assertEqual(sum(v == "open" for v in jobs.values()), 4)
            with self.assertRaises(BoardError):
                self.board.claim(BAD)
            self.assertEqual(path.read_bytes(), malformed)

    def test_plan_and_directory_errors_are_not_per_job_errors(self):
        self.plan.write_bytes(b"PRIVATE")
        with self.assertRaises(BoardError) as caught:
            self.board.snapshot()
        self.assertNotIn("PRIVATE", str(caught.exception))
        self.plan.write_bytes((FOLDER / "plan.example.json").read_bytes())
        self.folder.rmdir()
        self.folder.write_bytes(b"PRIVATE")
        with self.assertRaises(BoardError):
            self.board.snapshot()

    def test_successful_claim_despite_unrelated_bad_file_and_refresh_after_repair(self):
        controller = create(self.root / "profile").controller
        self.addCleanup(controller.close)
        settle(controller)
        self.assertEqual(len(controller.jobs), 5)
        bad = controller.root / SOURCE / self.bad.name
        bad.parent.mkdir(exist_ok=True)
        bad.write_bytes(b"PRIVATE")
        controller.command("claim", GOOD)
        settle(controller)
        self.assertEqual(len(controller.jobs), 5)
        self.assertEqual(controller.jobs[GOOD], "mine")
        self.assertEqual(controller.jobs[BAD], "damaged")
        self.assertEqual(sum(v == "open" for v in controller.jobs.values()), 3)
        self.assertNotIn("PRIVATE", controller.message)
        self.assertEqual(bad.read_bytes(), b"PRIVATE")
        controller.command("claim", BAD)
        self.assertIsNone(controller.request)
        bad.unlink()
        controller.command("refresh")
        settle(controller)
        self.assertEqual(controller.jobs[GOOD], "mine")
        self.assertEqual(controller.jobs[BAD], "open")

    def test_successful_mutation_remains_distinct_from_failed_refresh(self):
        controller = create(self.root / "profile").controller
        self.addCleanup(controller.close)
        settle(controller)
        for action, phrase, state in (("claim", "Réservation effectuée", "mine"),
                                     ("release", "Visite libérée", "open")):
            with patch.object(Board, "snapshot", side_effect=BoardError("PRIVATE")):
                controller.command(action, GOOD)
                settle(controller)
            self.assertTrue(controller.error)
            self.assertIn(phrase, controller.message)
            self.assertNotIn("PRIVATE", controller.message)
            controller.command("refresh")
            settle(controller)
            self.assertEqual(controller.jobs[GOOD], state)
