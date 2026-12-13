"""SYN-ENRICHED-D-v1. Standalone replay checkpoints and private-data exclusion."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/py4gw"))
import enriched_atlas as atlas


class EnrichedAtlas(unittest.TestCase):
    def test_self_contained_repeatable_no_native_handles(self):
        raw = atlas.build()
        self.assertEqual(raw, atlas.build())
        self.assertNotIn(b"__SYNTHETIC__", raw)
        self.assertNotIn(b'"native":', raw)
        self.assertNotIn(b'"login":', raw)
        self.assertNotIn(b"http:", raw)
        self.assertNotIn(b"https:", raw)
        encoded, = re.findall(rb'<script type="application/json" id="fixture">(.*?)</script>', raw)
        document = json.loads(encoded)
        self.assertEqual(document, atlas.checkpoints())
        self.assertEqual(document["data"]["source"], "synthetic")
        self.assertNotIn("72100", atlas.canonical(document["data"]))
        self.assertNotIn("72101", atlas.canonical(document["data"]))

    def test_state_hashes_and_gap(self):
        document = atlas.checkpoints()
        results = document["checkpoints"]
        self.assertEqual([s["t_ms"] for s in results], [0, 100, 250, 310, 500, 650, 900, 1000, 1100, 1500])
        for cp in results:
            state = atlas.replay(document["data"], cp["t_ms"])
            self.assertEqual(cp["digest"], sha256(atlas.canonical(state).encode("ascii")).hexdigest())
            self.assertEqual(cp["state"], state)
            for stream in ("events", "interactions", "quests"):
                self.assertTrue(all(entry["t_ms"] <= cp["t_ms"] for entry in state[stream]))
        self.assertIsNone(results[0]["state"]["entities"][0]["profile"]["name_ref"])
        self.assertEqual(results[-1]["state"]["entities"], [])
