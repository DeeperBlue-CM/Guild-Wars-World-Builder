"""SYN-ENRICHED-LOAD-v1. Fast boundary checks for the one-hour benchmark."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/py4gw"))
import benchmark_enriched as load


class EnrichedLoad(unittest.TestCase):
    def test_seek_across_weapon_revision_and_distinct_streams(self):
        # A revision on frame 61 precedes the cut and one on 122 follows it.
        first, elapsed = load.measure(190, 12)
        again, _ = load.measure(190, 12)
        self.assertEqual(first, again)
        self.assertEqual(first["seek_frames"], 120)
        self.assertEqual(first["states"]["rows"], 190 * 12)
        self.assertEqual(first["events"]["rows"], 190 * 6)
        self.assertEqual(first["interactions"]["rows"], 4)
        self.assertEqual(first["revisions"], 12 + 3)
        self.assertLess(first["reads"], first["states"]["rows"])
        self.assertEqual(len({first[k]["sha256"] for k in ("states", "events", "interactions")}), 3)
        self.assertTrue(all(v >= 0 for v in elapsed.values()))

    def test_mismatch_refused_and_next_run_works(self):
        with patch.object(load, "_seek", return_value={"entities": []}):
            with self.assertRaises(ValueError):
                load.measure(2, 2)
        result, _ = load.measure(1, 2)
        self.assertEqual(result["states"]["rows"], 2)
        self.assertEqual(result["events"]["rows"], 3)
        self.assertEqual(result["seek_frames"], 1)

    def test_invalid_scenario(self):
        for ticks, agents in [(0, 100), (1, 1), (False, 20)]:
            with self.assertRaises(ValueError):
                load.measure(ticks, agents)
