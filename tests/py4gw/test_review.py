"""SYN-REVIEW-01 and SYN-SOURCE-01. No host, server or credentials."""
import copy
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
from atlas_demo import create_demo
import visit_backup
from WorldBuilder.gwwb_world.analysis import analyze
from WorldBuilder.gwwb_world.atlas import build_board
from WorldBuilder.gwwb_world.visit import encode_visit, decode_visit


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_restored_reviews_have_same_evidence_and_baseline_diff(self):
        demo = self.root / "demo"
        before = create_demo(demo)
        backup, board = self.root / "archive", self.root / "board"
        digest = visit_backup.create(demo, backup)
        self.assertEqual(visit_backup.restore(backup, board, digest), 7)
        review = json.loads((demo / "review.json").read_bytes())
        baseline = (demo / "12" / "agents.json").read_bytes()
        page = board / "replay.html"
        replay = build_board(board, "synthetic", page, review=review, maps=demo / "maps")
        self.assertEqual(before, replay)
        self.assertEqual(page.read_bytes(), (demo / "Atlas.html").read_bytes())
        changed = copy.deepcopy(review)
        changed["placements"][0]["agent"]["flags"] = 4
        changed["revision"] += 1
        updated = build_board(board, "synthetic", page, review=changed, baseline=baseline)
        self.assertEqual(updated["review_scope"], before["review_scope"])
        diff = updated["export"]["report"]["diff"]
        self.assertEqual(diff["agents"], dict(added=[], removed=[], changed=[1]))
        self.assertEqual(diff["baseline_sha256"], sha256(baseline).hexdigest())
        self.assertEqual((demo / "12" / "agents.json").read_bytes(), baseline)

    def test_scope_depends_on_original_bytes_even_if_analysis_is_identical(self):
        before = create_demo(self.root)
        file = self.root / "synthetic" / "12-gadget-1-1.json"
        visit = decode_visit(file.read_bytes())
        visit["samples"][0]["observations"][0]["x"] += 1
        file.write_bytes(encode_visit((12, "gadget", 1, 1), "synthetic", 0, visit["samples"]))
        after = build_board(self.root, "synthetic", self.root / "replay.html")
        self.assertEqual(before["analysis"], after["analysis"])
        self.assertNotEqual(before["review_scope"], after["review_scope"])

    def test_unsupported_source_claims_excluded_from_evidence_without_rewriting(self):
        source = "py4gw-reforged"
        folder = self.root / source
        folder.mkdir()
        (self.root / "plan.json").write_text(json.dumps(dict(version=1, jobs=[
            dict(map_id=12, category="dialogue", context=1, slot=1)])))
        frames = []
        for i in range(2):
            dialogue = dict(id=30+i, text=None, choices=[dict(id=1, text=None)], selected=1 if i == 0 else None)
            point = dict(local_id=1, model_id=3, x=10, y=12, z=None, plane=1, dialogue_ref=30+i)
            frames.append(dict(t_ms=500*i, dialogue=dialogue, observations=[point],
                               quests=[dict(id=8, state="absent"), dict(id=9, state="active")]))
        raw = encode_visit((12, "dialogue", 1, 1), source, 500, frames)
        path = folder / "12-dialogue-1-1.json"
        path.write_bytes(raw)
        original = decode_visit(raw)
        analysis = analyze([original])
        self.assertEqual(original, decode_visit(raw))
        self.assertFalse(analysis["dialogues"][0]["choices"][0]["selected"])
        self.assertEqual(analysis["dialogues"][0]["choices"][0]["targets"], [])
        self.assertEqual([g["sample"] for g in analysis["gaps"] if g["kind"] == "source_claim"], [0, 1])
        payload = build_board(self.root, source, self.root / "atlas.html")
        self.assertIsNone(payload["review_scope"])
        self.assertEqual(payload["analysis"], analysis)
        quality, = payload["quality"]["visits"]
        self.assertEqual(quality["unsupported_source_samples"], 2)
        self.assertEqual(quality["dialogue_samples_without_selection"], 2)
        self.assertEqual(quality["unknown_quest_states"], 2)
        self.assertEqual(quality["sha256"], sha256(raw).hexdigest())
        first = payload["visits"][0]["samples"][0]
        self.assertIsNone(first["dialogue"]["selected"])
        self.assertEqual([q["state"] for q in first["quests"]], ["unknown","active"])
        self.assertEqual(path.read_bytes(), raw)

    def test_unknown_quest_keeps_group_comparison_spatial_only(self):
        visits = []
        for i, state in enumerate(["absent", "unknown"]):
            obs = [dict(local_id=n, model_id=7, x=n+i, y=0, z=None, plane=1, dialogue_ref=None)
                   for n in (1, 2)]
            frames = [dict(t_ms=0, observations=obs, quests=[dict(id=8, state=state)], dialogue=None)]
            data = encode_visit((12, "enemy", 1, i+1), "py4gw-reforged", 0, frames)
            visits.append(decode_visit(data))
        groups = analyze(visits)["groups"]
        self.assertEqual(len(groups), 2)
        for group in groups:
            self.assertEqual(group["repeats"], 1)
            self.assertIn("spatiale uniquement", group["detail"])
            self.assertIsNone(group["independent"])

    def test_quest_comparison_does_not_use_unsupported_absence(self):
        visits = []
        for i, state in enumerate(["active", "absent"]):
            obs = dict(local_id=1, model_id=3+i, x=0, y=0, z=None, plane=1, dialogue_ref=None)
            frames = [dict(t_ms=0, observations=[obs], quests=[dict(id=8, state=state)], dialogue=None)]
            data = encode_visit((12, "npc", i+1, 1), "py4gw-reforged", 0, frames)
            visits.append(decode_visit(data))
        self.assertFalse(analyze(visits)["conditions"])
        self.assertTrue(analyze([dict(v, source="synthetic") for v in visits])["conditions"])
