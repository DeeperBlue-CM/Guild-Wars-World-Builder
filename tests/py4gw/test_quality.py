"""SYN-QUALITY-01. No client or network access."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"
sys.path.insert(0, str(ROOT))
from gwwb_world.quality import quality_report
from gwwb_world.visit import decode_visit, encode_visit


def visit():
    point = dict(local_id=1, model_id=None, x=22, y=12, z=0, plane=0, dialogue_ref=9)
    dialogue = dict(id=9, choices=[dict(id=10, text="PRIVATE_LABEL")],
                    text="PRIVATE_LABEL", selected=None)
    first = dict(observations=[point], t_ms=4000, quests=None, dialogue=dialogue)
    second = dict(observations=[], t_ms=4000, quests=[], dialogue=None)
    third = dict(first, t_ms=7001, observations=[dict(point, model_id=1, z=None, plane=None)],
                 dialogue=dict(dialogue, selected=10), quests=[dict(id=44, state="unknown")])
    return encode_visit((12, "dialogue", 1, 1), "synthetic", 12000, [first, second, third])


class QualityTests(unittest.TestCase):
    def test_quality_has_no_private_text_or_inferred_losses(self):
        raw = visit()
        digest = sha256(raw).hexdigest()
        report = quality_report([decode_visit(raw)], [digest], 3000)
        self.assertNotIn("PRIVATE_LABEL", json.dumps(report))
        self.assertEqual(report["totals"], dict(observations=2, samples=3,
                                               empty_samples=1, interval_alerts=4))
        row, = report["visits"]
        self.assertEqual(row["sha256"], digest)
        self.assertIsNone(row["source_losses"])
        for key in ("unknown_z", "unknown_model", "unknown_plane", "unknown_quest_states",
                    "dialogue_samples_without_selection", "samples_without_quest_data"):
            self.assertEqual(row[key], 1)
        self.assertEqual([x["kind"] for x in row["intervals"]],
                         ["before_first", "tie", "gap", "after_last"])
        self.assertEqual(row["intervals"][2], dict(start_ms=4000, end_ms=7001, sample=2, kind="gap"))

    def test_empty_legacy_and_binding(self):
        legacy = encode_visit((1, "npc", 1, 1), "synthetic", 3000,
                              [dict(t_ms=0, observations=[dict(local_id=1, model_id=1,
                               x=0, y=0, z=0, plane=0, dialogue_ref=None)])])
        parsed = decode_visit(legacy)
        row, = quality_report([parsed], [sha256(legacy).hexdigest()], 3000)["visits"]
        self.assertEqual(row["visit_version"], 1)
        self.assertEqual(row["interval_alerts"], 0)
        self.assertEqual(row["samples_without_quest_data"], 1)
        self.assertIsNone(quality_report([], [], 3000)["source_losses"])
        with self.assertRaises(ValueError):
            quality_report([parsed], [], 3000)

    def test_partial_report_cli_is_deterministic_and_unknown_input_is_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "PRIVATE_PATH.json"
            raw = visit()
            path.write_bytes(raw)

            def run():
                return subprocess.run([sys.executable, "-B", "-m", "gwwb_world.quality", str(path)],
                                      cwd=ROOT, capture_output=True, timeout=15)

            result = run()
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout, run().stdout)
            self.assertEqual(json.loads(result.stdout)["visits"][0]["sha256"], sha256(raw).hexdigest())
            self.assertEqual(path.read_bytes(), raw)
            path.write_bytes(b'{"invalid":"PRIVATE_INPUT"}')
            failed = run()
            self.assertNotEqual(failed.returncode, 0)
            self.assertFalse(failed.stdout)
            self.assertNotIn(b"PRIVATE", failed.stderr)
