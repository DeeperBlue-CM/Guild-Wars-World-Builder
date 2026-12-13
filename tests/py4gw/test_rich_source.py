"""SYN-SOURCE-E-v1. No gameplay, recordings or network access."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/py4gw/WorldBuilder"))
from gwwb_world.agent_events import CAPACITY, PRODUCED
from gwwb_world.profiles import replay_frames
from gwwb_world.rich_source import RichSynthetic
from gwwb_world.rich_validation import validate_frame


def _collect(times, category="npc"):
    source = RichSynthetic()
    frames = []
    previous = -1
    for t_ms in times:
        frame = source.capture(category, t_ms)
        validate_frame(frame, previous)
        previous = t_ms
        frames.append(frame)
    return frames


class RichSource(unittest.TestCase):
    def test_monotonic_reset_recovery_and_no_shared_data(self):
        for category in ("npc", "enemy"):
            source = RichSynthetic()
            expected = _collect([0, 500], category)
            first = source.capture(category, 0)
            self.assertEqual(len(first["entities"]), 2)
            self.assertEqual(first["quests"], [dict(t_ms=0, quest=501, state="active")])
            self.assertEqual(first, expected[0])
            first["entities"][0]["change"]["values"]["level"] = 20
            first["interactions"][0]["offered"].clear()
            first["window"]["events"][0]["value"] = 1
            first["quests"].clear()
            for invalid in (False, 0, -1, 0.1, 2**64, "PRIVATE"):
                with self.assertRaisesRegex(ValueError, "^Invalid synthetic evidence$"):
                    source.capture(category, invalid)
            for invalid in ("gadget", "dialogue", "enemy" if category == "npc" else "npc", None):
                with self.assertRaises(ValueError):
                    source.capture(invalid, 500)
            self.assertEqual(source.capture(category, 500), expected[1])
            source.begin()
            self.assertEqual(source.capture(category, 0), expected[0])

    def test_profile_history_effect_coverage_and_reappearance(self):
        frames = _collect(range(0, 31_001, 500))

        def at(t):
            return replay_frames(frames, t)["entities"]

        self.assertIsNone(at(0)[0]["profile"]["name_ref"])
        self.assertEqual(at(1000)[0]["profile"]["name_ref"], at(1000)[1]["profile"]["name_ref"])
        self.assertEqual(at(5500)[0]["revision"], 3)
        self.assertEqual(at(5500)[0]["profile"]["weapon"], 15)
        self.assertEqual(at(5500)[1]["state"]["bleeding"], True)
        self.assertEqual([at(t)[1]["state"]["burning"] for t in (0, 3000, 6000, 8500)],
                         [None, True, False, None])
        self.assertEqual(at(3000)[2]["state"]["owner"], 2)
        self.assertEqual([entity["local_id"] for entity in at(6500)], [1, 2, 3])
        self.assertEqual([entity["local_id"] for entity in at(7000)], [1, 2])
        self.assertEqual([entity["local_id"] for entity in at(10000)], [1, 2, 4])
        self.assertEqual(at(10000)[2]["revision"], 1)
        self.assertEqual(at(30000)[1]["checked_ms"], 30000)
        self.assertEqual(at(30000)[1]["revision"], 1)

    def test_enemy_pair_survives_delayed_start(self):
        frames = _collect([3100, 5800, 6100], "enemy")
        self.assertEqual([len(frame["entities"]) for frame in frames], [2, 2, 3])
        for frame in frames[:2]:
            a, b = frame["entities"]
            self.assertEqual(a["model"], b["model"])
            self.assertEqual(a["state"]["x"], b["state"]["x"])
            self.assertNotEqual(a["state"]["y"], b["state"]["y"])

    def test_exact_windows_independent_of_cadence(self):
        end = 14_999
        frames = _collect([0, 999, 1000, 1500, 1501, 4200, 8368, 9100, 13453, end])
        single = _collect([end])[0]
        events = [row for frame in frames for row in frame["window"]["events"]]
        self.assertEqual(events, single["window"]["events"])
        self.assertEqual({e["code"] for e in events}, PRODUCED)
        self.assertEqual(len(PRODUCED), 32)
        impacts = [e for e in events if e["code"] == 30]
        self.assertEqual(len(impacts), 2)
        self.assertEqual(impacts[0], impacts[1])
        self.assertEqual((impacts[0]["actor"], impacts[0]["recipient"]), (1, 2))
        self.assertEqual(frames[4]["window"]["events"], [])
        for stream in ("quests", "interactions"):
            self.assertEqual([row for frame in frames for row in frame[stream]], single[stream])
        opening, sent, confirmed, gadget, unconfirmed, *rest = single["interactions"]
        self.assertIn(sent["sent"], opening["offered"])
        self.assertEqual(sent["sent"], confirmed["for_choice"])
        self.assertTrue(gadget["gadget"])
        self.assertIsNone(gadget["dialogue"])
        self.assertIn(unconfirmed["sent"], gadget["inferred"])
        self.assertIs(unconfirmed["offered_natively"], False)
        self.assertTrue(all(row["interaction"] != gadget["interaction"] for row in rest))
        self.assertEqual([row["state"] for row in single["quests"]],
                         ["active", "completed", "unknown", "active", "completed"])
        raw = json.dumps(single, allow_nan=False)
        for forbidden in ("72100", "72101", "72102", '"native"', '"login"', '"text"'):
            self.assertNotIn(forbidden, raw)

    def test_saturated_gap_retains_tail_and_unknown_losses(self):
        end = 2**64 - 1
        frame = _collect([end])[0]
        window = frame["window"]
        self.assertTrue(window["possibly_full"])
        self.assertEqual(len(window["events"]), CAPACITY)
        self.assertIsNone(window["source_sequence"])
        self.assertIsNone(window["source_losses"])
        tail = _collect([end - 15_000, end])[1]["window"]["events"]
        self.assertEqual(window["events"][-len(tail):], tail)
        self.assertEqual({e["code"] for e in tail}, PRODUCED)


class RichValidation(unittest.TestCase):
    def setUp(self):
        self.frame = _collect([14_999])[0]

    def reject(self, previous=-1):
        with self.assertRaisesRegex(ValueError, "^Invalid synthetic evidence$"):
            validate_frame(self.frame, previous)

    def invalid(self, row, **values):
        for field, malformed in values.items():
            saved = row[field]
            row[field] = malformed
            with self.subTest(field=field):
                self.reject()
            row[field] = saved

    def test_every_object_is_closed_and_text_is_rejected(self):
        def probe(row):
            if type(row) is list:
                for value in row:
                    probe(value)
            elif type(row) is dict:
                row["PRIVATE"] = "PRIVATE"
                self.reject()
                del row["PRIVATE"]
                for key in list(row):
                    value = row.pop(key)
                    self.reject()
                    row[key] = "PRIVATE"
                    self.reject()
                    row[key] = value
                    probe(value)

        original = deepcopy(self.frame)
        probe(self.frame)
        self.assertEqual(original, self.frame)
        validate_frame(self.frame)

    def test_identity_state_and_nested_fields(self):
        entity = self.frame["entities"][0]
        self.invalid(entity, local_id=True, model=0, revision=2, checked_ms=15000)
        self.invalid(entity["state"], hp=True, casting_skill=21, dead=1, burning=0, owner=1,
                     x=None, y=float("inf"), z=float("nan"), vx=2**63, plane=-1)
        self.invalid(entity["change"]["values"], level=0, chest=False, name_ref=[], hands=2**64)
        self.invalid(entity["change"], previous_check_ms=0)
        self.invalid(entity["state"], owner=4)
        self.invalid(self.frame["entities"][1], local_id=1)
        entity["model"] = None
        validate_frame(self.frame)
        self.invalid(entity, change=None)
        self.frame["entities"].reverse()
        self.reject()

    def test_action_roles_units_codes_and_window_risks(self):
        window = self.frame["window"]
        self.invalid(window, possibly_full=0, competing_reader=None, unsupported=[],
                     source_sequence=0, source_losses=0)
        events = {e["code"]: e for e in window["events"]}
        self.invalid(events[1], code=43, kind="effect", value=0, magnitude=0, unit="signed")
        self.invalid(events[1], code=True, value=1.0, actor=-1)
        self.invalid(events[17], actor=1, recipient=None, magnitude=False)
        self.invalid(events[4], recipient=2)
        self.invalid(events[16], value=2)
        self.invalid(events[32], magnitude=0.1)
        self.invalid(events[33], magnitude=0)
        self.invalid(events[80], unit="seconds", magnitude=float("nan"))
        self.invalid(window, events=[events[1]] * CAPACITY)
        window["possibly_full"] = True
        self.invalid(window, events=[events[1]] * (CAPACITY + 1))

    def test_interactions_quests_and_per_stream_order(self):
        rows = self.frame["interactions"]
        self.invalid(rows[0], offered=[1, 1], inferred=[12], gadget=1, instance=0, context=0)
        self.invalid(rows[0], offered=[2, 1], inferred=[True], dialogue={}, subject=1.0)
        self.invalid(rows[1], sent=True, offered_natively=1)
        self.invalid(rows[2], response=0, for_choice=1.0, interaction=-1)
        quests = self.frame["quests"]
        self.invalid(quests[0], state="absent", quest=False)
        self.invalid(quests[1], state="active")
        for stream in (quests, rows, self.frame["window"]["events"]):
            self.invalid(stream[-1], t_ms=15000)
            self.invalid(stream[-1], t_ms=0)
            self.invalid(stream[0], t_ms=True)
        for previous in (False, -2, 0, 14_999, 15_000):
            self.reject(previous)
