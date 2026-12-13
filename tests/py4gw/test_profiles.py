"""SYN-PROFILS-D-v1. Preserve revisions and distinguish absent, unknown and false."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/py4gw/WorldBuilder"))
from gwwb_world.enriched_demo import demo, replay
from gwwb_world.profiles import ProfileBook, replay_frames


class Profiles(unittest.TestCase):
    def setUp(self):
        self.book = ProfileBook()
        self.a = dict(native=88440, login=0, npc=True, model=11, weapon_signal=1,
                      casting=True, skill=14, hp=0.8, energy=0.5, max_hp=215, max_energy=30,
                      hp_regen=0, energy_regen=-1, bleeding=False, burning=False, name_ready=False)
        self.b = dict(self.a, native=88441, owner=88440, name_ready=True)
        self.values = dict(level=12, primary=2, secondary=8, chest=10, weapon=1, name="PRIVATE")
        self.reads = []

    def read(self, key):
        self.reads.append(key)
        return self.values

    def test_coverage_counts_tracks_not_distinct_names_without_refreshing(self):
        self.values.update(name_ref=44)
        self.book.observe(0, [self.a, self.b], self.read)
        self.book.observe(500, [self.a, self.b], self.read)
        self.assertEqual(self.book.coverage({44: "PRIVATE"}), dict(
            total=2, named=2, resolved=2, main=2, other=0, age_ms=500))
        self.assertEqual(self.book.coverage({44: None})["resolved"], 0)
        self.assertIsNone(self.book.coverage()["resolved"])
        self.assertEqual(len(self.reads), 2)
        self.book.observe(1000, [], self.read)
        self.assertEqual(self.book.coverage({44: "PRIVATE"}), dict(
            total=0, named=0, resolved=0, main=0, other=0, age_ms=None))

    def test_slow_profile_fast_state_and_implicit_armour_change(self):
        frames = [self.book.observe(0, [self.a], self.read)]
        self.a.update(bleeding=True, hp=0.4, effects_covered=True, casting=False)
        frames.append(self.book.observe(500, [self.a], self.read))
        self.assertEqual(len(self.reads), 1)
        self.assertIsNone(frames[-1]["entities"][0]["change"])
        before = replay_frames(frames, 0)["entities"][0]["state"]
        after = replay_frames(frames, 500)["entities"][0]["state"]
        self.assertIsNone(before["burning"])
        self.assertIs(before["bleeding"], False)
        self.assertEqual(before["hp_regen"], 0)
        self.assertEqual(before["energy_regen"], -1)
        self.assertEqual(before["casting_skill"], 14)
        self.assertIsNone(after["casting_skill"])
        self.assertTrue(after["bleeding"])
        self.assertIs(after["burning"], False)
        self.values.update(name_ref=45)
        self.a.update(name_ready=True)
        frames.append(self.book.observe(1000, [self.a], self.read))
        self.values.update(weapon=3)
        self.a.update(weapon_signal=3)
        frames.append(self.book.observe(1500, [self.a], self.read))
        self.values.update(chest=15)
        frames.append(self.book.observe(31_499, [self.a], self.read))
        frames.append(self.book.observe(31_500, [self.a], self.read))
        self.assertEqual(len(self.reads), 4)
        self.assertEqual(replay_frames(frames, 31_499)["entities"][0]["profile"]["chest"], 10)
        last = replay_frames(frames, 31_500)["entities"][0]
        self.assertEqual((last["revision"], last["profile"]["chest"]), (4, 15))
        self.assertEqual(frames[-1]["entities"][0]["change"]["previous_check_ms"], 1500)
        self.assertNotIn("PRIVATE", json.dumps(frames))
        self.assertNotIn("88440", json.dumps(frames))

    def test_homonyms_ambiguity_players_owner_and_gap(self):
        self.values.update(name_ref=5)
        rows = [self.b, dict(self.a, native=88442, login=7), self.a, dict(self.a, native=88443, npc=False)]
        f = self.book.observe(0, rows, self.read)
        self.assertEqual(self.reads, [88440, 88441])
        one, two = f["entities"]
        self.assertNotEqual(one["local_id"], two["local_id"])
        self.assertEqual(two["state"]["owner"], one["local_id"])
        self.values.update(ambiguous=True)
        self.b.update(owner=88442)
        gap = self.book.observe(500, [], self.read)
        again = self.book.observe(1000, rows, self.read)
        self.assertIsNone(again["entities"][0]["change"]["values"]["name_ref"])
        self.assertIsNone(again["entities"][1]["state"]["owner"])
        self.assertGreater(again["entities"][0]["local_id"], two["local_id"])
        self.assertEqual(replay_frames([f, gap, again], 750)["entities"], [])
        with self.assertRaises(ValueError):
            replay_frames([again, gap], 1000)

    def test_failed_frame_does_not_commit_a_misleading_revision(self):
        first = self.book.observe(0, [self.a], self.read)
        with self.assertRaises(ValueError):
            self.book.observe(1, [self.a, self.a], self.read)
        self.a["model"] = 12
        with self.assertRaises(ValueError):
            self.book.observe(1, [self.a], lambda _: None)
        second = self.book.observe(1, [self.a], self.read)
        self.assertEqual(second["entities"][0]["local_id"], 2)
        second["entities"][0]["change"] = None
        with self.assertRaises(ValueError):
            replay_frames([first, second], 1)

    def test_replay_determinism_seek_and_isolation(self):
        data = demo()
        frozen = deepcopy(data)
        self.assertEqual(data, demo())
        linear = {t: replay(data, t) for t in (0, 100, 250, 500, 650, 1000, 1500)}
        for t in reversed(linear):
            self.assertEqual(replay(data, t), linear[t])
        self.assertEqual(len(linear[250]["events"]), 3)
        self.assertNotIn("response", linear[650]["interactions"][-1])
        self.assertEqual(linear[1500]["entities"], [])
        linear[0]["entities"][0]["profile"]["level"] = 99
        self.assertEqual(data, frozen)
        with self.assertRaises(ValueError):
            replay(dict(data, source="py4gw-reforged"), 100)
