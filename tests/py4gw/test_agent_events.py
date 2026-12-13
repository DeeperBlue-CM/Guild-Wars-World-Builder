"""SYN-ACTIONS-D-v1. No listener access."""
from pathlib import Path
import json
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/py4gw/WorldBuilder"))
from gwwb_world.agent_events import event_window, PRODUCED


class Events(unittest.TestCase):
    def setUp(self):
        self.local = {60011: 1, 60012: 2}
        self.hit = dict(t_ms=12, code=30, agent=60011, target=60012, magnitude=-0.25)

    def test_capacity_loss_and_competing_readers(self):
        for size in (999, 1000, 1001):
            window = event_window([dict(self.hit, t_ms=i) for i in range(size)], self.local,
                                  competing_reader=True)
            self.assertEqual(len(window["events"]), min(size, 1000))
            self.assertEqual(window["events"][0]["t_ms"], max(0, size - 1000))
            self.assertEqual(window["possibly_full"], size >= 1000)
            self.assertTrue(window["competing_reader"])
            self.assertIsNone(window["source_losses"])
            self.assertIsNone(window["source_sequence"])
        self.assertIsNone(event_window([], self.local)["source_losses"])

    def test_roles_masking_and_equal_impacts(self):
        cast = dict(t_ms=1, code=1, agent=60012, value=9, target=0)
        rows = [cast, self.hit, self.hit, dict(self.hit, target=77001),
                dict(self.hit, agent=77001), dict(self.hit, agent=77001, target=77002),
                dict(self.hit, code=43, value=9), dict(self.hit, code=33, magnitude=0.1)]
        window = event_window(rows, self.local)
        self.assertTrue(window["unsupported"])
        cast, a, b, player, foe, heal = window["events"]
        self.assertEqual((cast["actor"], cast["recipient"], cast["value"]), (2, None, 9))
        self.assertEqual((a["actor"], a["recipient"], a["unit"], a["magnitude"]),
                         (2, 1, "fraction", -0.25))
        self.assertEqual(a, b)
        self.assertEqual((player["actor"], player["recipient"]), (None, 1))
        self.assertEqual((foe["actor"], foe["recipient"]), (2, None))
        self.assertEqual(heal["magnitude"], 0.1)
        for marker in ("60011", "60012", "77001", "77002"):
            self.assertNotIn(marker, json.dumps(window))

    def test_all_published_codes_and_invalid_data(self):
        self.assertEqual(len(PRODUCED), 32)
        rows = [dict(t_ms=1, code=code, agent=60011, value=1) for code in sorted(PRODUCED)]
        result = {e["code"]: e for e in event_window(rows, self.local)["events"]}
        self.assertEqual(set(result), PRODUCED)
        self.assertEqual(result[80]["unit"], "milliseconds")
        self.assertEqual(result[17]["unit"], "seconds")
        self.assertEqual(result[34]["unit"], "unverified")
        self.assertEqual(result[51]["unit"], "fraction")
        self.assertEqual(result[50]["unit"], "amount")
        for invalid in (dict(code=32, magnitude=0.1), dict(code=33, magnitude=-0.1),
                        dict(magnitude=float("nan")), dict(code=True), dict(t_ms=11),
                        dict(code=2, value="PRIVATE")):
            with self.assertRaisesRegex(ValueError, "^Invalid synthetic evidence$"):
                event_window([self.hit, dict(self.hit, **invalid)], self.local)
