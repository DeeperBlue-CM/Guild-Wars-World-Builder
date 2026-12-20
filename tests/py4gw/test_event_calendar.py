"""SYN-CAL-01. Calendar context of UTC instants from the declared gwwb-calendar file (ADR 0003)."""
import copy
import contextlib
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
import event_calendar as cal  # noqa: E402

DOC = cal.load()


def utc(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def ctx(text, doc=DOC):
    return cal.context(utc(text), doc)


class ShippedCalendar(unittest.TestCase):
    def test_validates_and_references_sources(self):
        self.assertEqual(DOC["format"], "gwwb-calendar")
        ids = [event["id"] for event in DOC["events"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("wintersday", ids)
        self.assertEqual(DOC["status"], "declared")

    def test_every_event_has_a_finite_window_under_a_month(self):
        for event in DOC["events"]:
            start, end, phases = cal._occurrence(event, 2026, {})
            self.assertLess(start, end, event["id"])
            self.assertLessEqual(end - start, timedelta(days=32), event["id"])
            for _, p_start, p_end in phases:
                self.assertLess(p_start, p_end)
                self.assertGreaterEqual(p_start, start)


class Contexts(unittest.TestCase):
    def test_wintersday_first_day_before_rift_warden(self):
        result = ctx("2026-12-20T14:54")
        self.assertEqual(result["kind"], "festival")
        self.assertEqual(cal.key(result), "festival:wintersday")

    def test_phase_start_is_a_boundary(self):
        self.assertEqual(ctx("2026-12-20T19:00")["kind"], "boundary")
        self.assertEqual(ctx("2026-12-19T19:30")["kind"], "boundary")
        self.assertEqual(ctx("2026-12-19T17:00")["kind"], "baseline")

    def test_finale_across_the_year(self):
        result = ctx("2027-01-01T12:00")
        self.assertEqual(cal.key(result), "festival:wintersday+wintersday/finale+wintersday/rift-warden")

    def test_trailing_npcs_after_the_window_are_not_baseline(self):
        self.assertEqual(cal.key(ctx("2027-01-05T12:00")), "festival:wintersday/trailing-npcs")
        self.assertEqual(cal.key(ctx("2027-01-15T12:00")), "baseline")
        self.assertEqual(cal.key(ctx("2026-11-05T12:00")), "festival:halloween/trailing-npcs")

    def test_overlapping_events_are_both_listed(self):
        self.assertEqual(cal.key(ctx("2026-10-20T12:00")), "festival:breast-cancer-awareness-month+halloween")

    def test_unknown_instant(self):
        for value in (None, datetime(2026, 12, 20, 12, 0), "2026-12-20T12:00Z", 1766232000):
            result = cal.context(value, DOC)
            self.assertEqual(result, dict(kind="unknown", active=[], boundary=[], week=None))
            self.assertEqual(cal.key(result), "unknown")

    def test_other_offsets_are_converted(self):
        paris = timezone(timedelta(hours=1))
        self.assertEqual(cal.context(datetime(2026, 12, 20, 15, 54, tzinfo=paris), DOC),
                         ctx("2026-12-20T14:54"))

    def test_weekly_rotation_bucket(self):
        self.assertEqual(ctx("2026-12-21T14:59")["week"], "2026-12-14")
        self.assertEqual(ctx("2026-12-21T15:00")["week"], "2026-12-21")
        self.assertEqual(ctx("2026-12-27T23:00")["week"], "2026-12-21")

    def test_deterministic(self):
        self.assertEqual(json.dumps(ctx("2027-01-01T12:00"), sort_keys=True),
                         json.dumps(ctx("2027-01-01T12:00"), sort_keys=True))

    def test_override_replaces_one_year_only(self):
        doc = copy.deepcopy(DOC)
        doc["overrides"].append(dict(event="dragon-festival", year=2027, start="2027-07-10T19:00Z",
                                     end="2027-07-17T19:00Z", source="official-events"))
        cal.validate(doc)
        self.assertEqual(cal.key(ctx("2027-06-30T12:00", doc)), "baseline")
        self.assertEqual(cal.key(ctx("2027-07-12T12:00", doc)), "festival:dragon-festival")
        self.assertEqual(cal.key(ctx("2026-06-30T12:00", doc)), "festival:dragon-festival")


class Rejections(unittest.TestCase):
    def mutated(self, change):
        doc = copy.deepcopy(DOC)
        change(doc)
        with self.assertRaises(ValueError):
            cal.validate(doc)

    def test_rejects_malformed_documents(self):
        self.mutated(lambda d: d.update(version=2))
        self.mutated(lambda d: d.update(extra=1))
        self.mutated(lambda d: d["events"][0].update(source="nowhere"))
        self.mutated(lambda d: d["events"][0].update(start="13-01T00:00"))
        self.mutated(lambda d: d["events"][0].update(start="02-29T00:00"))
        self.mutated(lambda d: d["events"][0].update(end=d["events"][0]["start"]))
        self.mutated(lambda d: d["events"].append(copy.deepcopy(d["events"][0])))
        self.mutated(lambda d: d["events"][0]["areas"].append(dict(name="X", change="guess", source="gww-calendar")))
        self.mutated(lambda d: d["rules"].update(boundary_margin_minutes=-1))
        self.mutated(lambda d: d["overrides"].append(dict(event="wintersday", year=2026, start="2026-12-20T20:00Z",
                                                          end="2026-12-19T20:00Z", source="gww-calendar")))

    def test_cli_constant_error_without_echo(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.json"
            path.write_text('{"secret": "do-not-echo"}', encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cal.main(["--calendar", str(path), "--at", "2026-12-20T15:00Z"]), 2)
            self.assertNotIn("do-not-echo", err.getvalue())

    def test_cli_prints_context(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cal.main(["--at", "2026-12-20T15:00Z"]), 0)
        self.assertEqual(json.loads(out.getvalue())["key"], "festival:wintersday")


if __name__ == "__main__":
    unittest.main()
