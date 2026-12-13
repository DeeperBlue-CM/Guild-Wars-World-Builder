"""SYN-B2-01. Spatial coverage concerns observed points, never reachability."""

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"))
from gwwb_world.atlas import build_board
from gwwb_world.coverage import coverage_index
from gwwb_world.visit import decode_visit, encode_visit


def visit(points, *, map_id=12, context=1, category="npc", slot=1, source="synthetic"):
    samples = []
    for i, (x, y, plane) in enumerate(points):
        obs = dict(local_id=1, model_id=None, plane=plane, x=x, y=y, z=None, dialogue_ref=None)
        samples.append(dict(t_ms=500*i, observations=[obs]))
    return decode_visit(encode_visit((map_id, category, context, slot), source, samples[-1]["t_ms"], samples))


class CoverageTests(unittest.TestCase):
    def test_cells_are_half_open_in_both_axes_and_never_fill_between_points(self):
        points = [(-256, 0, 0), (-0.01, 255.99, 0), (-256.01, -0.5, 0),
                  (0, 0, 0), (256, 256, 0), (900000000, 900000000, 0)]
        result = coverage_index([visit(points)])
        self.assertEqual(result["cell_size"], 256)
        self.assertIsNone(result["reachable_cells"])
        layer, = result["layers"]
        self.assertEqual([(c["i"], c["j"]) for c in layer["cells"]],
                         [(-1, 0), (-2, -1), (0, 0), (1, 1), (3515625, 3515625)])
        self.assertEqual(layer["cells"][0]["evidence"], [dict(visit=0, sample=0, t_ms=0, local_id=1)])

    def test_copies_and_repeated_frames_do_not_inflate_sector_counts(self):
        points = [(1, 1, 0), (2, 1, 0), (300, 1, 0), (1, 1, 0)]
        visits = [visit(points), visit(points, slot=2)]
        initial = copy.deepcopy(visits)
        result = coverage_index(visits)
        self.assertEqual(coverage_index(visits), result)
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        self.assertEqual(initial, visits)
        first, second = result["layers"][0]["cells"]
        self.assertEqual([r["visit"] for r in first["evidence"]], [0, 1])
        self.assertEqual([r["sample"] for r in second["evidence"]], [2, 2])
        for cell in (first, second):
            for ref in cell["evidence"]:
                sample = visits[ref["visit"]]["samples"][ref["sample"]]
                self.assertEqual(ref["t_ms"], sample["t_ms"])
                self.assertEqual(ref["local_id"], sample["observations"][0]["local_id"])

    def test_map_context_domain_plane_and_unknown_are_disjoint(self):
        points = [(1, 1, 0)]
        visits = [visit(points+[(1, 1, None), (1, 1, 1)]), visit(points, map_id=13),
                  visit(points, context=2), visit(points, category="gadget")]
        layers = coverage_index(visits)["layers"]
        self.assertEqual(len(layers), 6)
        self.assertEqual({(l["map_id"], l["context"], l["category"], l["plane"]) for l in layers},
                         {(12, 1, "npc", None), (12, 1, "npc", 0), (12, 1, "npc", 1),
                          (13, 1, "npc", 0), (12, 2, "npc", 0), (12, 1, "gadget", 0)})
        self.assertTrue(all(len(l["cells"][0]["evidence"]) == 1 for l in layers))
        with self.assertRaises(ValueError):
            coverage_index([visit(points), visit(points, source="py4gw-reforged")])

    def test_empty_plan_and_missing_job_do_not_create_empty_geographic_census(self):
        self.assertEqual(coverage_index([])["layers"], [])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = dict(map_id=13, category="npc", context=2, slot=1)
            (root / "plan.json").write_text(json.dumps(dict(version=1, jobs=[job])), encoding="utf-8")
            data = build_board(root, "synthetic", root / "Atlas.html")
            self.assertEqual(data["missing"], [(13, "npc", 2, 1)])
            self.assertEqual(data["coverage"]["layers"], [])
            self.assertIsNone(data["coverage"]["reachable_cells"])

    def test_v2_unknown_plane_and_dialogue_text_stay_out_of_known_cell_evidence(self):
        frame = dict(t_ms=0, quests=[dict(id=81, state="unknown")],
                     dialogue=dict(id=14, text="SYNTHETIC_LABEL", choices=[], selected=None),
                     observations=[dict(local_id=7, model_id=3, plane=None, x=5, y=8, z=0, dialogue_ref=14)])
        data = encode_visit((12, "dialogue", 1, 1), "synthetic", 0, [frame])
        result = coverage_index([decode_visit(data)])
        only, = result["layers"]
        self.assertIsNone(only["plane"])
        self.assertNotIn("SYNTHETIC_LABEL", json.dumps(result))
        self.assertNotIn("quests", json.dumps(result))
