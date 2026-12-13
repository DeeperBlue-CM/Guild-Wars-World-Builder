"""Two local clients on a common temporary share. No game or host required."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"))
from gwwb_world.board import Board, BoardError
from gwwb_world.visit import encode_visit

OWNER, OTHER = "a" * 32, "b" * 32
SOURCE = "synthetic"
JOB = (2, "npc", 1, 1)
NEXT = (1, "gadget", 4, 2)
PLAN = {"version": 1, "jobs": [
    dict(map_id=m, category=c, context=k, slot=s) for m, c, k, s in (JOB, NEXT)
]}


def visit(job=JOB, x=3, source=SOURCE):
    observation = dict(local_id=1, model_id=2, x=x, y=4, z=None, plane=None, dialogue_ref=None)
    return encode_visit(job, source, 100, [dict(t_ms=0, observations=[observation])])


def race(*calls):
    ready = Barrier(len(calls))

    def run(call):
        ready.wait()
        try:
            call()
            return True
        except BoardError:
            return False

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return list(pool.map(run, calls))


class BoardTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.plan = self.root / "plan.json"
        self.plan.write_text(json.dumps(PLAN), encoding="utf-8")
        self.directory = self.root / SOURCE
        self.target = self.directory / "2-npc-1-1.json"
        self.a = Board(self.root, OWNER, SOURCE)
        self.b = Board(self.root, OTHER, SOURCE)

    def test_strict_plan_and_job_identity(self):
        self.assertEqual(list(self.a.statuses().items()), [(JOB, "open"), (NEXT, "open")])
        for job in [(True, "gadget", 4, 2), (2, "npc", 1.0, 1), (2, "../x", 1, 1),
                    (2, "npc", 0, 1), (2, "npc", 1, 2**31), (2, "npc", 1, 3)]:
            with self.assertRaises(BoardError):
                self.a.claim(job)
        for invalid in [b"\xff", b'{"version":1,"version":1,"jobs":[]}',
                        b'{"version":true,"jobs":[]}', b'{"version":1,"jobs":[],"PRIVATE":0}',
                        json.dumps(dict(PLAN, jobs=PLAN["jobs"] * 2)).encode(),
                        json.dumps(dict(PLAN, jobs=[dict(PLAN["jobs"][0], slot=False)])).encode()]:
            self.plan.write_bytes(invalid)
            for operation in (self.a.statuses, lambda: self.a.claim(JOB)):
                with self.assertRaises(BoardError) as caught:
                    operation()
                self.assertNotIn("PRIVATE", str(caught.exception))
        self.assertFalse(self.directory.exists())

    def test_existing_share_and_strict_credentials(self):
        missing = self.root / "missing"
        for root, owner, source in [(missing, OWNER, SOURCE), (self.root, "A" * 32, SOURCE),
                                    (self.root, "PRIVATE", SOURCE), (self.root, OWNER, "../x")]:
            with self.assertRaises(BoardError) as caught:
                Board(root, owner, source)
            self.assertNotIn("PRIVATE", str(caught.exception))
            self.assertNotIn(str(root), str(caught.exception))
        self.assertFalse(missing.exists())

    def test_concurrent_claim_and_cancellation(self):
        won = race(lambda: self.a.claim(JOB), lambda: self.b.claim(JOB))
        self.assertEqual(sum(won), 1)
        winner, loser = (self.a, self.b) if won[0] else (self.b, self.a)
        self.assertEqual(winner.statuses()[JOB], "mine")
        self.assertEqual(loser.statuses()[JOB], "busy")
        with self.assertRaises(BoardError):
            loser.release(JOB)
        with self.assertRaises(BoardError):
            loser.submit(JOB, visit())
        winner.release(JOB)
        self.assertEqual(loser.statuses()[JOB], "open")
        loser.claim(JOB)
        self.assertEqual(winner.statuses()[JOB], "busy")

    def test_concurrent_submit_and_release_cannot_both_win(self):
        self.a.claim(JOB)
        twin = Board(self.root, OWNER, SOURCE)
        won = race(lambda: self.a.submit(JOB, visit()), lambda: twin.release(JOB))
        self.assertEqual(sum(won), 1)
        self.assertEqual(self.b.statuses()[JOB], "submitted" if won[0] else "open")
        self.assertEqual(self.target.exists(), won[0])

    def test_first_submission_wins_and_survives_restart(self):
        self.a.claim(JOB)
        twin = Board(self.root, OWNER, SOURCE)
        data = (visit(), visit(x=5))
        won = race(lambda: self.a.submit(JOB, data[0]), lambda: twin.submit(JOB, data[1]))
        self.assertEqual(sum(won), 1)
        restarted = Board(self.root, OWNER, SOURCE)
        expected = data[won.index(True)]
        restarted.submit(JOB, expected)
        for change in (lambda: self.b.claim(JOB), lambda: self.b.submit(JOB, expected),
                       lambda: restarted.release(JOB), lambda: restarted.submit(JOB, data[won.index(False)])):
            with self.assertRaises(BoardError):
                change()
        self.assertEqual(self.target.read_bytes(), expected)
        self.assertEqual(self.b.statuses()[JOB], "submitted")
        for path in self.directory.iterdir():
            self.assertNotIn(OWNER, path.name)
            self.assertNotIn(OWNER.encode(), path.read_bytes())

    def test_sources_independent_and_invalid_bytes_never_published(self):
        self.a.claim(JOB)
        alternate = Board(self.root, OWNER, "py4gw-reforged")
        self.assertEqual(alternate.statuses()[JOB], "open")
        alternate.claim(JOB)
        for data in (b"PRIVATE", visit()[:-1], visit(NEXT), visit(source="py4gw-reforged")):
            with self.assertRaises(BoardError) as caught:
                self.a.submit(JOB, data)
            self.assertNotIn("PRIVATE", str(caught.exception))
            self.assertFalse(self.target.exists())
        self.a.submit(JOB, visit())
        self.assertEqual(alternate.statuses()[JOB], "mine")
        self.assertEqual(list(self.directory.glob("*.part")), [])

    def test_failure_leaves_claim_recoverable_only_by_owner(self):
        self.a.claim(JOB)
        with patch("gwwb_world.board.os.fsync", side_effect=OSError("PRIVATE")):
            with self.assertRaises(BoardError) as caught:
                self.a.submit(JOB, visit())
        self.assertNotIn("PRIVATE", str(caught.exception))
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.directory.glob("*.part")), [])
        orphan = self.directory / "earlier.part"
        orphan.write_bytes(b"interrupted")
        self.assertEqual(self.b.statuses()[JOB], "busy")
        restarted = Board(self.root, OWNER, SOURCE)
        restarted.claim(JOB)
        restarted.submit(JOB, visit())
        self.assertEqual(orphan.read_bytes(), b"interrupted")
        self.assertEqual(self.b.statuses()[JOB], "submitted")

    def test_damaged_visit_preserved_and_never_reported_submitted(self):
        self.a.claim(JOB)
        self.target.write_bytes(b"damaged")
        for call in (self.b.statuses, lambda: self.a.release(JOB), lambda: self.a.submit(JOB, visit())):
            with self.assertRaises(BoardError):
                call()
        self.assertEqual(self.target.read_bytes(), b"damaged")
