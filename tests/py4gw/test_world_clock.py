"""SYN-CLOCK-01 and SYN-SEASON-02. Span clock records and calendar context (ADR 0003, option D).

Synthetic data only: invented sessions, maps and times. No real recording.
"""
import contextlib
from datetime import datetime
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
import event_calendar  # noqa: E402
import population_report  # noqa: E402
from WorldBuilder.gwwb_world import world_clock, world_context  # noqa: E402
from WorldBuilder.gwwb_world.world_recorder import WorldRecorder  # noqa: E402
from WorldBuilder.gwwb_world.world_store import load_session  # noqa: E402
from WorldBuilder.gwwb_world.world_synthetic import SyntheticWorld  # noqa: E402


def utc(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


WINTERSDAY = utc("2026-12-21T12:00:00Z")      # Inside Wintersday, far from any start or end.
BASELINE = utc("2027-03-01T12:00:00Z")        # Outside every declared window.
NEAR_START = utc("2026-12-19T19:30:00Z")      # 30 minutes before Wintersday starts.
SESSION = "c" * 32


class Clock:
    def __init__(self):
        self.ms = 0

    def seconds(self):
        return self.ms / 1000

    def elapsed(self):
        return self.ms


class ClockWorld(SyntheticWorld):
    """The synthetic world plus a wall clock, as the in-game source offers it."""

    def __init__(self, clock, utc_now):
        super().__init__(clock)
        if utc_now is not None:
            self.utc_now = utc_now


def record(home, utc_now, until=8000, step=500):
    clock = Clock()
    recorder = WorldRecorder(ClockWorld(clock.elapsed, utc_now), home, clock=clock.seconds)
    recorder.start()
    while clock.ms < until:
        clock.ms += step
        recorder.tick()
    recorder.stop()
    while recorder.saving is not None:
        recorder.saving.result(timeout=10)
        recorder.tick()
    recorder.close()
    return recorder


class ReadTests(unittest.TestCase):
    def test_minute_is_floored_and_bad_clocks_say_why(self):
        self.assertEqual(world_clock.read(lambda: utc("2026-12-20T15:04:59.900Z")), ("system", "2026-12-20T15:04Z"))
        self.assertEqual(world_clock.read(lambda: 0), ("implausible", None))
        self.assertEqual(world_clock.read(lambda: 5e9), ("implausible", None))
        self.assertEqual(world_clock.read(lambda: float("nan")), ("error", None))
        self.assertEqual(world_clock.read(lambda: True), ("error", None))
        self.assertEqual(world_clock.read(lambda: "now"), ("error", None))

        def broken():
            raise OSError("clock")
        self.assertEqual(world_clock.read(broken), ("error", None))


class RecordTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def data(self, **changes):
        values = dict(source="synthetic", session=SESSION, span=1, t_ms=0, status="system",
                      utc="2026-12-21T12:00Z")
        values.update(changes)
        return world_clock.record(**values)

    def test_name_is_its_hash_and_tamper_is_refused(self):
        data = self.data()
        path = world_clock.write(self.root, data)
        self.assertEqual(path.stem, sha256(data).hexdigest())
        self.assertEqual(world_clock.write(self.root, data), path)  # Idempotent.
        self.assertEqual(world_clock.load(path)["utc"], "2026-12-21T12:00Z")
        path.chmod(0o600)
        path.write_bytes(data.replace(b"12:00Z", b"13:00Z"))
        with self.assertRaises(ValueError):
            world_clock.load(path)

    def test_invalid_records_are_refused(self):
        for changes in (dict(status="system", utc=None), dict(status="error", utc="2026-12-21T12:00Z"),
                        dict(status="maybe", utc=None), dict(utc="2026-12-21T12:00:30Z"),
                        dict(utc="1999-01-01T00:00Z"), dict(session="S" * 32), dict(span=0), dict(t_ms=-1),
                        dict(source="Py4GW")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.data(**changes)

    def test_two_different_records_for_one_span_are_a_conflict(self):
        world_clock.write(self.root, self.data())
        world_clock.write(self.root, self.data(span=2, t_ms=4000))
        world_clock.write(self.root, self.data(utc="2027-03-01T12:00Z"))
        (self.root / world_clock.FOLDER / ("0" * 64 + ".json")).write_text("{}")
        records, conflicts, skipped = world_clock.index(self.root)
        self.assertEqual(sorted(records), [(SESSION, 2)])
        self.assertEqual((conflicts, skipped), (1, 1))
        self.assertEqual(world_clock.index(self.root / "missing"), ({}, 0, 0))


class RecorderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / "sessions" / "synthetic"

    def test_one_record_per_span_linked_to_the_session(self):
        recorder = record(self.home, lambda: WINTERSDAY)
        session, rows = load_session(recorder.last_saved["path"])
        spans = [(row["span"], row["t_ms"]) for row in rows if row.get("row") == "span"]
        self.assertGreaterEqual(len(spans), 2)  # The synthetic route changes map.
        records, conflicts, _ = world_clock.index(self.root)
        self.assertEqual(conflicts, 0)
        self.assertEqual(sorted((span, body["t_ms"]) for (_, span), body in records.items()), spans)
        for body in records.values():
            self.assertEqual(body["session"], session["session"])
            self.assertEqual(body, dict(body, clock="system", utc="2026-12-21T12:00Z"))
        state = recorder.state()
        self.assertEqual((state["clock_spans"], state["clock_failed"], state["clock_unknown"]), (len(spans), 0, 0))

    def test_failing_clock_never_stops_the_recording(self):
        def broken():
            raise OSError("clock")
        recorder = record(self.home, broken)
        self.assertEqual(recorder.last_saved["status"], "complete")
        records, _, _ = world_clock.index(self.root)
        self.assertTrue(records)
        self.assertEqual({body["clock"] for body in records.values()}, {"error"})
        self.assertEqual(recorder.state()["clock_unknown"], len(records))

    def test_a_source_without_a_clock_writes_nothing(self):
        record(self.home, None)
        self.assertEqual(world_clock.list_records(self.root), [])
        self.assertFalse((self.root / world_clock.FOLDER).exists())


class SpanContextTests(unittest.TestCase):
    """The span-wide resolver, on the shipped declared calendar."""

    def setUp(self):
        self.doc = event_calendar.load()

    def at(self, text):
        return datetime.fromisoformat(text.replace("Z", "+00:00"))

    def test_a_span_that_crosses_a_start_is_boundary(self):
        ctx = event_calendar.span_context(self.at("2026-12-19T12:00Z"), self.at("2026-12-19T23:00Z"), self.doc)
        self.assertEqual(ctx["kind"], "boundary")
        self.assertEqual(ctx["boundary"], ["wintersday"])
        self.assertEqual(ctx["active"], [dict(event="wintersday", phase=None)])

    def test_inside_one_state_keeps_its_key(self):
        ctx = event_calendar.span_context(self.at("2026-12-21T12:00Z"), self.at("2026-12-21T13:00Z"), self.doc)
        self.assertEqual(event_calendar.key(ctx), "festival:wintersday+wintersday/rift-warden")
        ctx = event_calendar.span_context(self.at("2027-03-01T12:00Z"), self.at("2027-03-01T12:00Z"), self.doc)
        self.assertEqual(event_calendar.key(ctx), "baseline")

    def test_weekly_reset_is_reported_not_merged_silently(self):
        ctx = event_calendar.span_context(self.at("2027-03-01T14:00Z"), self.at("2027-03-01T16:00Z"), self.doc)
        self.assertEqual((ctx["week"], ctx["week_end"]), ("2027-02-22", "2027-03-01"))

    def test_unknown_inputs(self):
        start = self.at("2027-03-01T12:00Z")
        self.assertEqual(event_calendar.span_context(start, start.replace(hour=11), self.doc)["kind"], "unknown")
        self.assertEqual(event_calendar.span_context(None, start, self.doc)["kind"], "unknown")
        self.assertEqual(event_calendar.span_context(start.replace(tzinfo=None), start, self.doc)["kind"], "unknown")


class SeasonTests(unittest.TestCase):
    """SYN-SEASON-02: the same place in Wintersday, in baseline time, near a start, and without a clock."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / "sessions" / "synthetic"
        self.variants = world_context.from_host({7: 8}, {7: "Square - Wintersday", 8: "Square"}.get)

    def build(self, *times):
        for value in times:
            record(self.home, None if value is None else (lambda value=value: value))
        report = population_report.build(population_report._manifests(self.root), self.variants,
                                         decor_root=self.root)
        regular = {c["calendar"]["key"]: c for p in report["places"] for c in p["contexts"]
                   if c["context"]["kind"] == "regular"}
        return report, regular

    def test_festival_time_on_a_regular_map_stays_out_of_the_baseline(self):
        report, regular = self.build(WINTERSDAY, BASELINE)
        self.assertEqual(report["version"], 3)
        self.assertEqual(set(regular), {"baseline", "festival:wintersday+wintersday/rift-warden"})
        festival = regular["festival:wintersday+wintersday/rift-warden"]
        self.assertFalse(festival["in_regular_baseline"])
        self.assertEqual(festival["calendar"]["events"],
                         [dict(event="wintersday", phase=None), dict(event="wintersday", phase="rift-warden")])
        self.assertEqual(festival["not_seen_in_regular"]["basis"],
                         "no baseline session of the regular map saw these models")
        # The synthetic route plays the same models at both times: nothing is festival-only.
        self.assertEqual(festival["not_seen_in_regular"]["models"], [])
        self.assertTrue(regular["baseline"]["in_regular_baseline"])
        self.assertNotIn("not_seen_in_regular", regular["baseline"])
        self.assertEqual(regular["baseline"]["sessions"], 1)

    def test_without_a_baseline_visit_nothing_is_called_regular(self):
        report, regular = self.build(WINTERSDAY, None, NEAR_START)
        self.assertEqual(set(regular), {"festival:wintersday+wintersday/rift-warden", "unknown", "boundary"})
        self.assertFalse(any(c["in_regular_baseline"] for p in report["places"] for c in p["contexts"]))
        self.assertEqual(regular["boundary"]["calendar"]["boundary"], ["wintersday"])
        self.assertIsNone(regular["unknown"]["not_seen_in_regular"]["models"])

    def test_a_record_for_another_span_time_is_a_conflict(self):
        recorder = record(self.home, lambda: BASELINE)
        records, _, _ = world_clock.index(self.root)
        for path in world_clock.list_records(self.root):
            path.unlink()
        for (session, span), body in records.items():
            world_clock.write(self.root, world_clock.record(source=body["source"], session=session, span=span,
                                                            t_ms=body["t_ms"] + 1, status="system", utc=body["utc"]))
        report, regular = self.build()
        self.assertEqual(set(regular), {"unknown"})
        self.assertGreater(report["calendar"]["clock_conflicts"], 0)
        self.assertEqual(recorder.last_saved["status"], "complete")

    def test_cli_prints_keys_never_times(self):
        self.build(WINTERSDAY, BASELINE)
        world_context.save(self.home, self.variants)
        out = self.home / "report.json"
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = population_report.main(["--home", str(self.home), "--out", str(out),
                                           *map(str, population_report._manifests(self.root))])
        self.assertEqual(code, 0)
        printed = buffer.getvalue()
        self.assertIn("calendar festival:wintersday", printed)
        self.assertIn("calendar baseline", printed)
        self.assertNotIn("2026-12-21T", printed)
        self.assertNotIn("2026-12-21T", out.read_text())  # The private report keeps keys and weeks only.
        self.assertEqual(json.loads(out.read_text())["calendar"]["status"], "declared")

    def test_cli_refuses_a_damaged_calendar(self):
        bad = self.home / "calendar.json"
        bad.write_text("{}")
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            code = population_report.main(["--home", str(self.home), "--calendar", str(bad)])
        self.assertEqual(code, 2)
        self.assertNotIn(str(self.home), errors.getvalue())


if __name__ == "__main__":
    unittest.main()
