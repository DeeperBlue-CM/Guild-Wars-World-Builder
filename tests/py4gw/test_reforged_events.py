"""SYN-EVENTS-F-01. Injected offline doubles only."""
from pathlib import Path
from types import SimpleNamespace
import json
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/py4gw/WorldBuilder"))
from gwwb_world.reforged_events import EventBatch, ReforgedEvents
from gwwb_world.agent_events import PRODUCED
from gwwb_world.rich_validation import validate_frame


START = 2**53 + 789
NPC = {81001: 1, 81002: 2}


def hit(t, code=30, agent=81001, target=81002, value=0, amount=-0.125):
    return (START + t, code, agent, value, target, amount)


class Event:
    def __init__(self, row):
        self.row = row

    def as_tuple(self):
        return self.row

    def __repr__(self):
        raise AssertionError("Raw records must never be formatted")


class Host:
    def __init__(self):
        self.calls = []
        self.active = True
        self.tick = START
        self.rows = []

    def get_tick_count64(self):
        self.calls.append("time")
        return self.tick

    def is_enabled(self):
        self.calls.append("status")
        return self.active

    def peek_events(self):
        self.calls.append("peek")
        return list(self.rows)

    def __getattr__(self, name):
        self.calls.append(name)
        raise AssertionError("Forbidden host access")


class ReforgedEventsTest(unittest.TestCase):
    def setUp(self):
        self.host = Host()
        self.adapter = ReforgedEvents.from_host(self.host, self.host)
        self.assertEqual(self.host.calls, [])
        self.adapter.begin()

    def tearDown(self):
        self.assertTrue(set(self.host.calls) <= {"time", "status", "peek"}, self.host.calls)

    def test_only_closed_ticks_and_repeated_snapshots(self):
        host, reader = self.host, self.adapter
        host.rows = [Event(hit(-1)), Event(hit(0))]
        self.assertEqual(reader.elapsed_ms(), 0)
        self.assertFalse(reader.capture(-1, 0, NPC)["events"])
        host.tick += 501
        host.rows.extend([Event(hit(1)), Event(hit(500)), Event(hit(500)), Event(hit(501))])
        first = reader.capture(0, reader.elapsed_ms(), NPC)
        self.assertEqual([r["t_ms"] for r in first["events"]], [1, 500, 500])
        self.assertEqual(first["events"][1], first["events"][2])
        self.assertIn("concurrence inconnue", reader.diagnostic)
        # Another event bearing the still-open frame timestamp arrives later.
        host.rows.append(Event(hit(501)))
        host.tick += 500
        second = reader.capture(500, reader.elapsed_ms(), NPC)
        self.assertEqual([r["t_ms"] for r in second["events"]], [501, 501])
        self.assertEqual(len(host.rows), 7)
        host.tick += 500
        self.assertEqual(reader.capture(1000, 1500, NPC)["events"], [])
        reader.begin()
        host.tick += 500
        self.assertEqual(reader.capture(-1, 499, NPC)["events"], [])

    def test_all_codes_roles_units_and_zero_target(self):
        self.host.tick += 51
        for code in sorted(PRODUCED):
            self.host.rows.append(Event(hit(22, code, value=1, amount=-0.5 if code == 32 else 0.5)))
        self.host.rows.extend([Event(hit(23, 1, target=0, value=15)), Event(hit(23, 43))])
        window = self.adapter.capture(-1, 50, NPC)
        self.assertTrue(window["unsupported"])
        events = window["events"]
        self.assertEqual([e["code"] for e in events], sorted(PRODUCED) + [1])
        self.assertIsNone(events[-1]["recipient"])
        by_code = {e["code"]: e for e in events[:-1]}
        for code, row in by_code.items():
            if code in (30, 31, 32, 33):
                expected = (2, 1)
            elif code in (1, 2, 13, 42):
                expected = (1, 2)
            elif code in (6, 17, 40, 41, 60):
                expected = (None, 1)
            else:
                expected = (1, None)
            self.assertEqual((row["actor"], row["recipient"]), expected)
        self.assertEqual(by_code[32]["magnitude"], -0.5)
        self.assertEqual(by_code[33]["magnitude"], 0.5)
        for code, unit in [(80, "milliseconds"), (18, "seconds"), (34, "unverified"),
                           (50, "amount"), (51, "fraction"), (32, "signed")]:
            self.assertEqual(by_code[code]["unit"], unit)
        validate_frame(dict(t_ms=50, entities=[], window=window, interactions=[], quests=[]))

    def test_nonlocal_or_ambiguous_endpoints_never_leave_the_adapter(self):
        self.host.rows = [hit(5), hit(5, agent=99001), hit(5, target=99002),
                          hit(6, 1, agent=99001, value=99123), hit(7, target=0)]
        self.host.tick += 501
        window = self.adapter.capture(-1, 500, NPC)
        self.assertEqual(len(window["events"]), 2)
        self.assertIsNone(window["events"][1]["actor"])
        for marker in ("99001", "99002", "99123", "81001", "81002", str(START)):
            self.assertNotIn(marker, json.dumps(window) + self.adapter.diagnostic)
        self.host.tick += 500
        self.host.rows = [hit(510)]
        self.assertFalse(self.adapter.capture(500, 1000, {81001: 1, 81002: 1})["events"])
        self.host.tick += 500
        self.host.rows = [hit(1111)]
        self.assertFalse(self.adapter.capture(1000, 1500, {81001: 1})["events"])

    def test_capacity_before_filters_and_unknown_loss(self):
        for count in (999, 1000, 1001):
            self.host.tick = START
            self.adapter.begin()
            self.host.tick += 2001
            self.host.rows = [hit(i + 1) for i in range(count)]
            window = self.adapter.capture(-1, 2000, NPC)
            self.assertEqual(window["possibly_full"], count >= 1000)
            self.assertIsNone(window["source_sequence"])
            self.assertIsNone(window["source_losses"])
            self.assertEqual(len(window["events"]), min(count, 1000))
            self.assertEqual(window["events"][0]["t_ms"], max(1, count - 999))
        self.host.tick += 500
        old = self.adapter.capture(2000, 2500, NPC)
        self.assertTrue(old["possibly_full"])
        self.assertFalse(old["events"])
        self.assertIn("saturation possible", self.adapter.diagnostic)

    def test_disabled_queue_missing_clock_and_clock_regression(self):
        self.host.active = False
        self.host.tick += 501
        self.assertEqual(self.adapter.elapsed_ms(), 500)
        self.assertFalse(self.adapter.capture(-1, 500, NPC)["events"])
        self.assertIn("inactive", self.adapter.diagnostic)
        self.assertNotIn("peek", self.host.calls)
        self.host.tick += 500
        self.assertEqual(self.adapter.elapsed_ms(), 1000)
        self.host.tick -= 5
        self.assertIsNone(self.adapter.elapsed_ms())
        self.host.tick += 1000
        self.assertIsNone(self.adapter.elapsed_ms())
        self.assertIn("instable", self.adapter.diagnostic)
        for system in (None, object()):
            reader = ReforgedEvents.from_host(self.host, system)
            reader.begin()
            self.assertIsNone(reader.elapsed_ms())
            self.assertFalse(reader.capture(-1, 0, NPC)["events"])
        self.assertNotIn("peek", self.host.calls)
        self.assertIn("désactivées", ReforgedEvents().diagnostic)

    def test_partial_host_surface_and_field_only_rows(self):
        system = self.host
        absent = ReforgedEvents.from_host(None, system)
        absent.begin()
        system.tick += 501
        self.assertEqual(absent.elapsed_ms(), 500)
        self.assertFalse(absent.capture(-1, 500, NPC)["events"])
        self.assertIn("absente", absent.diagnostic)
        system.rows = [SimpleNamespace(timestamp=START+12, event_type=1, agent_id=81001,
                                      value=93, target_id=81002, float_value=0.0,
                                      agent_max_hp=99999, private="SECRET")]
        window = self.adapter.capture(-1, 500, NPC)
        self.assertEqual(window["events"][0]["value"], 93)
        self.assertNotIn("SECRET", json.dumps(window))
        self.assertNotIn("99999", json.dumps(window))
        system.tick += 500
        self.assertFalse(self.adapter.capture(499, 1000, NPC)["events"])
        self.assertIn("incohérent", self.adapter.diagnostic)

    def test_skew_unstable_clock_and_recovery(self):
        self.host.tick += 501
        self.host.rows = [hit(123), hit(501)]
        frame = self.adapter.capture(-1, 700, NPC)
        self.assertEqual([e["t_ms"] for e in frame["events"]], [123])
        self.assertIn("décalées", self.adapter.diagnostic)
        self.host.tick += 500
        self.host.rows.extend([hit(999), hit(800)])
        self.assertFalse(self.adapter.capture(700, 1000, NPC)["events"])
        self.assertIn("instable", self.adapter.diagnostic)
        self.host.tick += 500
        self.host.rows.append(hit(1501))
        self.assertFalse(self.adapter.capture(1000, 1500, NPC)["events"])
        self.host.tick += 500
        self.assertEqual(self.adapter.capture(1500, 2000, NPC)["events"][0]["t_ms"], 1501)

    def test_cooperative_batches_and_invalid_data(self):
        batch = EventBatch(START, [hit(100), hit(100)], competing_reader=True, possibly_full=True)
        reader = ReforgedEvents(lambda previous, now: batch)
        frame = reader.capture(-1, 100, NPC)
        self.assertTrue(frame["competing_reader"])
        self.assertTrue(frame["possibly_full"])
        self.assertEqual(len(frame["events"]), 2)
        self.assertFalse(reader.capture(100, 200, NPC)["events"])
        self.assertIn("rejeté", reader.diagnostic)
        batch = EventBatch(START + 1, [hit(273)])
        self.assertFalse(reader.capture(200, 300, NPC)["events"])
        reader.begin()
        self.assertEqual(reader.capture(-1, 300, NPC)["events"][0]["t_ms"], 272)
        for invalid in [hit(15, 33), hit(15, 32, amount=0.5), hit(20, amount=float("nan")),
                        hit(15, agent=True), hit(-1), hit(21), hit(5, code=True),
                        hit(12, value=2**32), (0, "SECRET"), object()]:
            reader.begin()
            batch = EventBatch(START, [hit(1), invalid])
            self.assertFalse(reader.capture(-1, 20, NPC)["events"])
            self.assertNotIn("SECRET", reader.diagnostic)
        def throws(previous, now):
            raise RuntimeError("SECRET")
        reader = ReforgedEvents(throws)
        self.assertFalse(reader.capture(-1, 20, NPC)["events"])
        self.assertNotIn("SECRET", reader.diagnostic)
