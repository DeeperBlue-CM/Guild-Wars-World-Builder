"""Calendar context of a UTC instant, from the versioned gwwb-calendar file.

Usage:
  python -B tools/py4gw/event_calendar.py [--at 2026-12-20T15:00Z] [--calendar FILE]

Proposed in ADR 0003. The calendar is a declared reference (wiki dates), never
an observation. A context is one of:

- ``unknown``: no instant, or an instant without a UTC offset.
- ``boundary``: within the margin of any event or phase start or end. Never
  baseline and never festival, because the declared times may be off.
- ``festival``: inside an event window or one of its phases (phases may run
  after the window, for example NPCs that stay a week longer).
- ``baseline``: none of the above.

``week`` is the start of the weekly rotation (Monday 15:00 UTC) and is only a
bucket for rotating NPCs. Standard library only. Nothing is uploaded.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys
from typing import NoReturn

FORMAT = "gwwb-calendar"
VERSION = 1
DEFAULT = Path(__file__).resolve().parent / "event_calendar.json"
MAX_BYTES = 256 * 1024
_MONTH_DAY = re.compile(r"^(\d\d)-(\d\d)T(\d\d):(\d\d)$")
_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_CHANGES = {"decorated", "decorated_variant", "festival_npcs", "npc_appearance", "opened"}


def _fail() -> NoReturn:
    raise ValueError("Invalid calendar")


def _month_day(text):
    match = _MONTH_DAY.match(text) if type(text) is str else None
    if not match:
        _fail()
    month, day, hour, minute = (int(part) for part in match.groups())
    try:
        datetime(2000, month, day, hour, minute)  # 2000 is a leap year
    except ValueError:
        _fail()
    if month == 2 and day == 29:
        _fail()  # would not exist every year
    return month, day, hour, minute


def _instant(text):
    if type(text) is not str or not text.endswith("Z"):
        _fail()
    try:
        value = datetime.fromisoformat(text[:-1] + "+00:00")
    except ValueError:
        _fail()
    return value


def _keys(item, required, optional=()):
    if type(item) is not dict or not set(required) <= set(item) <= set(required) | set(optional):
        _fail()


def validate(doc):
    """Return the document if it is a valid gwwb-calendar v1, else raise ValueError."""
    _keys(doc, {"format", "version", "status", "timezone", "rules", "sources", "events", "overrides",
                "conflicts", "gaps"})
    if (doc["format"] != FORMAT or doc["version"] != VERSION or doc["status"] not in ("declared", "reviewed")
            or doc["timezone"] != "UTC"):
        _fail()
    rules = doc["rules"]
    _keys(rules, {"boundary_margin_minutes", "weekly_reset"})
    margin = rules["boundary_margin_minutes"]
    if type(margin) is not int or not 0 <= margin <= 1440:
        _fail()
    reset = rules["weekly_reset"]
    _keys(reset, {"weekday", "time"})
    if reset["weekday"] not in _WEEKDAYS:
        _fail()
    _month_day("01-01T" + reset["time"] if type(reset["time"]) is str else None)
    if type(doc["sources"]) is not list or not doc["sources"]:
        _fail()
    sources = set()
    for source in doc["sources"]:
        _keys(source, {"id", "title", "url", "revision", "revision_time", "retrieved", "license"})
        if (type(source["id"]) is not str or not _ID.match(source["id"]) or source["id"] in sources
                or type(source["url"]) is not str or not source["url"].startswith("https://")
                or not (source["revision"] is None or type(source["revision"]) is int)):
            _fail()
        sources.add(source["id"])
    if type(doc["events"]) is not list or not doc["events"]:
        _fail()
    events = set()
    for event in doc["events"]:
        _keys(event, {"id", "name", "size", "start", "end", "source", "phases", "areas"})
        if (type(event["id"]) is not str or not _ID.match(event["id"]) or event["id"] in events
                or event["size"] not in ("major", "minor") or event["source"] not in sources
                or _month_day(event["start"]) == _month_day(event["end"])
                or type(event["phases"]) is not list or type(event["areas"]) is not list):
            _fail()
        events.add(event["id"])
        phases = set()
        for phase in event["phases"]:
            _keys(phase, {"id", "start", "end", "source"}, {"every_minutes", "note"})
            if (type(phase["id"]) is not str or not _ID.match(phase["id"]) or phase["id"] in phases
                    or phase["source"] not in sources or _month_day(phase["start"]) == _month_day(phase["end"])):
                _fail()
            if "every_minutes" in phase and (type(phase["every_minutes"]) is not int or phase["every_minutes"] <= 0):
                _fail()
            phases.add(phase["id"])
        for area in event["areas"]:
            _keys(area, {"name", "change", "source"})
            if type(area["name"]) is not str or not area["name"] or area["change"] not in _CHANGES \
                    or area["source"] not in sources:
                _fail()
    if type(doc["overrides"]) is not list:
        _fail()
    seen = set()
    for override in doc["overrides"]:
        _keys(override, {"event", "year", "start", "end", "source"})
        key = (override["event"], override["year"])
        if (override["event"] not in events or type(override["year"]) is not int or key in seen
                or override["source"] not in sources
                or not _instant(override["start"]) < _instant(override["end"])):
            _fail()
        seen.add(key)
    if type(doc["conflicts"]) is not list or type(doc["gaps"]) is not list:
        _fail()
    return doc


def load(path=DEFAULT):
    with open(path, "rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        _fail()
    try:
        return validate(json.loads(data.decode("utf-8")))
    except (UnicodeDecodeError, json.JSONDecodeError):
        _fail()


def _at(year, text):
    month, day, hour, minute = _month_day(text)
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


def _after(start, text, inclusive=True):
    """First occurrence of MM-DDTHH:MM at or after start (strictly after if not inclusive)."""
    for year in (start.year, start.year + 1):
        value = _at(year, text)
        if value > start or (inclusive and value == start):
            return value
    _fail()


def _occurrence(event, year, overrides):
    """Window and phases of the event occurrence that starts in the given year."""
    override = overrides.get((event["id"], year))
    if override:
        start, end = _instant(override["start"]), _instant(override["end"])
    else:
        start = _at(year, event["start"])
        end = _after(start, event["end"], inclusive=False)
    phases = []
    for phase in event["phases"]:
        p_start = _after(start, phase["start"])
        phases.append((phase["id"], p_start, _after(p_start, phase["end"], inclusive=False)))
    return start, end, phases


def _week(instant, reset):
    hour, minute = (int(part) for part in reset["time"].split(":"))
    anchor = instant - timedelta(days=(instant.weekday() - _WEEKDAYS.index(reset["weekday"])) % 7)
    anchor = anchor.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if anchor > instant:
        anchor -= timedelta(days=7)
    return anchor.date().isoformat()


def _intervals(doc, first_year, last_year):
    """(event id, phase id or None, start, end) of every occurrence starting in those years."""
    overrides = {(item["event"], item["year"]): item for item in doc["overrides"]}
    for event in doc["events"]:
        for year in range(first_year, last_year + 1):
            start, end, phases = _occurrence(event, year, overrides)
            yield event["id"], None, start, end
            for phase, p_start, p_end in phases:
                yield event["id"], phase, p_start, p_end


def _aware(value):
    return type(value) is datetime and value.utcoffset() is not None


def context(instant, doc):
    """Calendar context of an aware datetime. Never raises for a valid calendar."""
    if not _aware(instant):
        return dict(kind="unknown", active=[], boundary=[], week=None)
    instant = instant.astimezone(timezone.utc)
    margin = timedelta(minutes=doc["rules"]["boundary_margin_minutes"])
    active, boundary = set(), set()
    for event, phase, p_start, p_end in _intervals(doc, instant.year - 1, instant.year):
        if p_start <= instant < p_end:
            active.add((event, phase or ""))
        if abs(instant - p_start) < margin or abs(instant - p_end) < margin:
            boundary.add(event)
    if boundary:
        kind = "boundary"
    elif active:
        kind = "festival"
    else:
        kind = "baseline"
    rows = [dict(event=event, phase=phase or None) for event, phase in sorted(active)]
    return dict(kind=kind, active=rows, boundary=sorted(boundary), week=_week(instant, doc["rules"]["weekly_reset"]))


def span_context(start, end, doc):
    """Context of a whole span from its UTC start to its end.

    A span that crosses any event or phase start or end, or comes within the
    margin of one, is ``boundary``: one key never covers two calendar states.
    ``week`` is the week of the start; ``week_end`` differs when the span
    crosses the weekly reset.
    """
    if not (_aware(start) and _aware(end)) or end < start:
        return dict(kind="unknown", active=[], boundary=[], week=None, week_end=None)
    start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    first, last = context(start, doc), context(end, doc)
    crossed = set(first["boundary"]) | set(last["boundary"])
    for event, _phase, p_start, p_end in _intervals(doc, start.year - 1, end.year):
        if start < p_start <= end or start < p_end <= end:
            crossed.add(event)
    week_end = _week(end, doc["rules"]["weekly_reset"])
    if crossed:
        seen = {(row["event"], row["phase"] or "") for row in first["active"] + last["active"]}
        active = [dict(event=event, phase=phase or None) for event, phase in sorted(seen)]
        return dict(kind="boundary", active=active, boundary=sorted(crossed), week=first["week"], week_end=week_end)
    return dict(first, week_end=week_end)


def key(ctx):
    """Stable scope key. Contexts with different keys are never merged."""
    if ctx["kind"] != "festival":
        return ctx["kind"]
    parts = [row["event"] + ("/" + row["phase"] if row["phase"] else "") for row in ctx["active"]]
    return "festival:" + "+".join(parts)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Calendar context of a UTC instant (offline).")
    parser.add_argument("--at", help="UTC instant such as 2026-12-20T15:00Z (default: now)")
    parser.add_argument("--calendar", default=str(DEFAULT))
    args = parser.parse_args(argv)
    try:
        doc = load(args.calendar)
        instant = _instant(args.at) if args.at else datetime.now(timezone.utc)
    except (OSError, ValueError):
        print("Cannot read the calendar or the instant.", file=sys.stderr)
        return 2
    ctx = context(instant, doc)
    print(json.dumps(dict(ctx, key=key(ctx)), sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
