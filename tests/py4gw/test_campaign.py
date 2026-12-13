"""SYN-CAMPAIGN-01, local synthetic files only, no host."""

from contextlib import redirect_stdout, redirect_stderr
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
import campaign
import visit_backup
from WorldBuilder.gwwb_world.board import Board
from WorldBuilder.gwwb_world.segments import manifest, write_segment
from WorldBuilder.gwwb_world.visit import encode_visit

JOBS = [(12, "npc", 1, i) for i in (1, 2, 3)] + [(13, "npc", 1, 1), (12, "npc", 2, 1)]
SOURCE = "synthetic"
OWNER = "a"*32


def samples(x=0):
    row = dict(local_id=1, model_id=None, x=x, y=2, z=None, plane=0, dialogue_ref=None)
    return [dict(t_ms=0, observations=[row], dialogue=None, quests=None)]


class CampaignTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.board = self.root / "plan"
        self.board.mkdir()
        self.folder = self.board / SOURCE
        self.catalog = self.root / "catalog.json"
        plan = dict(version=1, jobs=[dict(zip(visit_backup.KEYS, job)) for job in JOBS])
        (self.board / "plan.json").write_text(json.dumps(plan))
        self.one = Board(self.board, OWNER, SOURCE)
        self.two = Board(self.board, "b"*32, SOURCE)

    def write_catalog(self, rows):
        self.catalog.write_text(json.dumps(dict(version=1, objectives=rows)), encoding="utf-8")

    def test_priority_and_synthetic_team_restoration_keep_distinct_contexts(self):
        key = self.one.claim(JOBS[0])
        self.two.claim(JOBS[1])
        live = campaign.campaign(self.board)
        self.assertEqual(live["open_jobs"], [list(j) for j in JOBS[2:]])
        self.assertNotIn(OWNER, json.dumps(live))
        self.assertNotIn(key, json.dumps(live))
        raw = encode_visit(JOBS[0], SOURCE, 0, samples())
        self.one.submit(JOBS[0], raw)
        digest = sha256(raw).hexdigest()
        session = "c"*32
        part = write_segment(self.folder, JOBS[1], SOURCE, session, 0, samples())
        self.two.submit(JOBS[1], manifest(JOBS[1], SOURCE, session, 0, [part], "complete"))
        for i, x in ((2, 1), (4, 0)):
            self.one.claim(JOBS[i])
            self.one.submit(JOBS[i], encode_visit(JOBS[i], SOURCE, 0, samples(x)))
        self.write_catalog([dict(job=JOBS[3], campaign=1, plane=0, priority=1, team=2, review=None,
                                 counterexamples=[digest, "f"*64]),
                            dict(job=JOBS[0], campaign=1, plane=0, priority=2, team=1,
                                 review=dict(sha256=digest, verdict="retain"), counterexamples=[])])
        result = campaign.campaign(self.board, self.catalog)
        self.assertEqual(result["open_jobs"], [list(JOBS[3])])
        self.assertEqual((result["submitted"], result["distinct_measurements"]), (4, 3))
        self.assertIsNone(result["coverage_denominator"])
        first, retained, repeated, changed, other = result["objectives"]
        self.assertEqual(first["job"], list(JOBS[3]))
        self.assertEqual(first["counterexamples"], [digest])
        self.assertEqual(first["unresolved_counterexamples"], ["f"*64])
        self.assertEqual(retained["review"], "retain")
        self.assertEqual(repeated["same_measurements_as"], digest)
        self.assertEqual(repeated["evidence"]["unknown_model"], 1)
        self.assertIsNone(repeated["evidence"]["independent"])
        self.assertIsNone(changed["same_measurements_as"])
        self.assertIsNone(other["same_measurements_as"])
        snapshot, fresh = self.root / "backup", self.root / "restored"
        fingerprint = visit_backup.create(self.board, snapshot)
        self.assertEqual(visit_backup.restore(snapshot, fresh, fingerprint), 4)
        self.assertEqual(campaign.campaign(fresh, self.catalog), result)

    def test_stale_review_and_damage_never_open_a_submitted_job(self):
        self.one.claim(JOBS[0])
        self.one.submit(JOBS[0], encode_visit(JOBS[0], SOURCE, 0, samples()))
        self.write_catalog([dict(job=JOBS[0], campaign=None, plane=None, priority=2, team=None,
                                 review=dict(sha256="0"*64, verdict="retain"), counterexamples=[])])
        result = campaign.campaign(self.board, self.catalog)
        self.assertEqual(result["objectives"][0]["review"], "stale")
        (self.folder / visit_backup._filename(JOBS[0])).write_bytes(b"PRIVATE")
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(campaign.main([str(self.board), "--catalog", str(self.catalog)]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result["objectives"][0]["state"], "damaged")
        self.assertIn(list(JOBS[0]), result["review_jobs"])
        self.assertNotIn(list(JOBS[0]), result["open_jobs"])
        self.assertNotIn("PRIVATE", output.getvalue())

    def test_closed_catalog_and_neutral_errors(self):
        row = dict(job=JOBS[0], campaign=1, plane=0, priority=2, team=1, review=None, counterexamples=[])
        for rows in ([row, row], [dict(row, job=[88, "npc", 1, 1])], [dict(row, team="PRIVATE")],
                     [dict(row, counterexamples=["PRIVATE"])], [dict(row, priority=True)],
                     [dict(row, text="PRIVATE")]):
            self.write_catalog(rows)
            error, output = StringIO(), StringIO()
            with redirect_stderr(error), redirect_stdout(output):
                self.assertEqual(campaign.main([str(self.board), "--catalog", str(self.catalog)]), 1)
            self.assertEqual(output.getvalue(), "")
            self.assertNotIn("PRIVATE", error.getvalue())
