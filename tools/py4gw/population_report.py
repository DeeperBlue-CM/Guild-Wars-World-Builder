"""Population by place and season, from local world sessions. Private output.

Usage:
  python -B tools/py4gw/population_report.py [MANIFEST ...] [--home DIR] [--out FILE] [--allow-partial]
                                             [--calendar FILE]

Without MANIFEST it reads every saved and partial session under
<home>/sessions/py4gw-reforged. <home> defaults to %LOCALAPPDATA%/GWWB.

Each map is classified with the host's festival variant table copied by the
widget to <home>/host/map-variants.json (see world_context). Observations made
on a festival variant (for example a Wintersday outpost) are kept in their own
context and never added to the regular population of the same place. Without
the table every context is "unknown": nothing is assumed regular.

Each span also gets a calendar context (ADR 0003) from its clock record
(world_clock) and the declared event calendar (event_calendar.json): unknown,
boundary, festival or baseline. Only a regular map seen in a baseline span
joins the regular population. A span without a clock record, such as every
recording made before clock records existed, is unknown and stays out of it.

Tracks are not individuals: an agent that leaves the host arrays and comes
back gets a new track (world_book identity rule), so a long visit splits one
NPC into many tracks. Each model therefore also reports `at_least`, the most
tracks of that model present together in one sample. Different tracks in one
sample are different agents, so it is a lower bound on individuals, never an
estimate of them. Unknown models give no lower bound.

Decor models are compared by the MapContext facade's `file_id`, never by the
raw `model_file_id`: in field snapshots `file_id` is shared by props that look
alike (128 values over 604 props in one outpost) while `model_file_id` is
nearly unique per prop. That reading is an inference from the values, so the
basis is written next to the result. A snapshot without file ids gives no
decor models, not zero models.

The JSON written to --out holds model ids and decor counts taken from the game:
it stays on this computer. The text printed to the terminal holds counts only.
"""
import argparse
from collections import defaultdict
from datetime import timedelta
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import event_calendar  # noqa: E402
from WorldBuilder.gwwb_world import world_clock, world_context, world_props  # noqa: E402
from WorldBuilder.gwwb_world.world_store import load_session  # noqa: E402

FORMAT = "gwwb-population"
VERSION = 3
SOURCE = "py4gw-reforged"
DECOR_BASIS = ("decor file ids of this context absent from every baseline snapshot of the regular map; "
               "file_id read as the shared model id, an inference")
POPULATION_KINDS = ("npc_minipet", "neutral", "enemy", "ally", "gadget", "item", "spirit_pet", "minion")


def _manifests(root):
    found = []
    for status in ("saved", "partial"):
        folder = Path(root) / status
        if folder.is_dir():
            found += [path for path in sorted(folder.glob("*.json")) if len(path.stem) == 64]
    return found


UNKNOWN_CALENDAR = dict(kind="unknown", active=[], boundary=[], week=None, week_end=None)


def _context_key(context, calendar):
    return (context["kind"], context["event"] or "", event_calendar.key(calendar))


def _span_ends(rows):
    """Last time of each span: its break row, or its last row when it never closed."""
    ends, current = {}, None
    for row in rows:
        if row.get("row") == "span":
            current = row["span"]
            ends[current] = row["t_ms"]
        elif current is not None and type(row.get("t_ms")) is int:
            ends[current] = max(ends[current], row["t_ms"])
            if row.get("row") == "break":
                current = None
    return ends


class _Clocks:
    """Clock records read beside each session: <sessions>/<source>/clock next to saved/ and partial/."""

    def __init__(self, paths, calendar):
        self.calendar = calendar
        self.records, self.conflicts, self.skipped = {}, 0, 0
        clashes = set()
        for root in sorted({Path(path).parent.parent for path in paths}):
            records, conflicts, skipped = world_clock.index(root)
            self.conflicts += conflicts
            self.skipped += skipped
            for key, body in records.items():
                if key in self.records and self.records[key] != body:
                    clashes.add(key)
                self.records.setdefault(key, body)
        for key in clashes:
            del self.records[key]
        self.conflicts += len(clashes)

    def context(self, session, span, t_ms, end_ms):
        clock = self.records.get((session, span))
        if clock is None or clock["clock"] != "system":
            return UNKNOWN_CALENDAR
        if clock["t_ms"] != t_ms:
            self.conflicts += 1    # Names another span time: never trusted.
            return UNKNOWN_CALENDAR
        start = world_clock.parse(clock["utc"])
        return event_calendar.span_context(start, start + timedelta(milliseconds=max(0, end_ms - t_ms)),
                                           self.calendar)


def _entry():
    return dict(map_ids=set(), sessions=set(), frames=0, duration_ms=0, context=None, calendar=None,
                events=set(), boundary=set(), weeks=set(), kinds=defaultdict(dict), decor=[], decor_files=set())


def _place(places, context, calendar, map_id):
    base = context["base_map_id"] if context["base_map_id"] is not None else map_id
    entry = places[base][_context_key(context, calendar)]
    entry["context"] = context
    entry["calendar"] = calendar["kind"]
    entry["events"].update((row["event"], row["phase"] or "") for row in calendar["active"])
    entry["boundary"].update(calendar["boundary"])
    entry["weeks"].update(week for week in (calendar["week"], calendar.get("week_end")) if week)
    return entry


def build(paths, variants, *, allow_partial=False, decor_root=None, calendar=None):
    if calendar is None:
        calendar = event_calendar.load()
    clocks = _Clocks(paths, calendar)
    places = defaultdict(lambda: defaultdict(_entry))
    skipped = 0
    for path in paths:
        partial = Path(path).parent.name == "partial"
        try:
            record, rows = load_session(path, allow_partial=allow_partial or partial)
        except (OSError, ValueError):
            skipped += 1
            continue
        ends = _span_ends(rows)
        span_map = span_start = None
        span_calendar = UNKNOWN_CALENDAR
        for row in rows:
            kind = row.get("row")
            if kind == "span":
                span_map, span_start = row.get("map_id"), row["t_ms"]
                span_calendar = clocks.context(record["session"], row["span"], span_start, ends[row["span"]])
                continue
            context = world_context.classify(span_map, variants)
            entry = _place(places, context, span_calendar, span_map)
            if span_map is not None:
                entry["map_ids"].add(span_map)
            entry["sessions"].add(record["session"])
            if kind == "break":
                entry["duration_ms"] += max(0, row["t_ms"] - (span_start or 0))
                continue
            entry["frames"] += 1
            together = defaultdict(int)
            for track in row.get("tracks", ()):
                if track["kind"] not in POPULATION_KINDS:
                    continue
                models = entry["kinds"][track["kind"]]
                item = models.setdefault(track["model"], dict(tracks=set(), observations=0, at_least=0))
                item["tracks"].add((record["session"], track["id"]))
                item["observations"] += 1
                together[track["kind"], track["model"]] += 1
            for (kind, model), count in together.items():
                item = entry["kinds"][kind][model]
                item["at_least"] = max(item["at_least"], count)
    if decor_root is not None:
        for path in world_props.list_snapshots(decor_root):
            try:
                snap = world_props.load(path)
            except (OSError, ValueError):
                skipped += 1
                continue
            context = world_context.classify(snap["map_id"], variants)
            # Decor is read once, at the span start.
            moment = clocks.context(snap["session"], snap["span"], snap["t_ms"], snap["t_ms"])
            entry = _place(places, context, moment, snap["map_id"])
            entry["map_ids"].add(snap["map_id"])
            files = {row.get("file_id") for row in snap["context"].get("props") or ()} - {None}
            entry["decor_files"].update(files)
            entry["decor"].append(dict(map_id=snap["map_id"], native=snap["native"]["count"],
                                       native_status=snap["native"]["status"], context=snap["context"]["count"],
                                       context_status=snap["context"]["status"],
                                       models=len(files) if files else None))
    report = _finish(places, variants, skipped + clocks.skipped)
    report.update(calendar=dict(status=calendar["status"], clock_conflicts=clocks.conflicts))
    return report


def _baseline(key):
    """Regular map for the host and baseline time for the calendar."""
    return key[0] == "regular" and key[2] == "baseline"


def _finish(places, variants, skipped):
    result = []
    for base in sorted(places, key=lambda value: (value is None, value or 0)):
        contexts = []
        regular_models = set()
        regular_files = set()
        for key, entry in places[base].items():
            if _baseline(key):
                for models in entry["kinds"].values():
                    regular_models.update(model for model in models if model is not None)
                regular_files.update(entry["decor_files"])
        for key in sorted(places[base]):
            entry = places[base][key]
            kinds = {}
            for kind, models in sorted(entry["kinds"].items()):
                rows = [dict(model=model, tracks=len(item["tracks"]), observations=item["observations"],
                             at_least=item["at_least"] if model is not None else None)
                        for model, item in models.items()]
                rows.sort(key=lambda row: (row["model"] is None, row["model"] or 0))
                kinds[kind] = dict(tracks=sum(row["tracks"] for row in rows),
                                   at_least=sum(row["at_least"] for row in rows if row["at_least"] is not None),
                                   models=sum(row["model"] is not None for row in rows),
                                   unknown_model_tracks=sum(row["tracks"] for row in rows if row["model"] is None),
                                   by_model=rows)
            calendar = dict(kind=entry["calendar"], key=key[2], boundary=sorted(entry["boundary"]),
                            events=[dict(event=event, phase=phase or None) for event, phase in sorted(entry["events"])],
                            weeks=sorted(entry["weeks"]))
            item = dict(context=entry["context"], calendar=calendar, map_ids=sorted(entry["map_ids"]),
                        sessions=len(entry["sessions"]), frames=entry["frames"], duration_ms=entry["duration_ms"],
                        kinds=kinds,
                        decor=sorted(entry["decor"], key=lambda d: (d["map_id"], d["native"] or 0, d["context"] or 0)),
                        decor_models=len(entry["decor_files"]) if entry["decor_files"] else None,
                        in_regular_baseline=_baseline(key))
            if not _baseline(key):
                seen = {row["model"] for kind in kinds.values() for row in kind["by_model"] if row["model"] is not None}
                # An inference, never a fact: absence from regular sessions is not proof.
                item["not_seen_in_regular"] = dict(
                    basis="no baseline session of the regular map saw these models" if regular_models
                    else "no baseline session of the regular map yet",
                    models=sorted(seen - regular_models) if regular_models else None,
                    decor_basis=DECOR_BASIS if regular_files
                    else "no decor file ids from a baseline snapshot of the regular map yet",
                    decor_models=sorted(entry["decor_files"] - regular_files) if regular_files else None)
            contexts.append(item)
        result.append(dict(base_map_id=base, contexts=contexts))
    return dict(format=FORMAT, version=VERSION, source=SOURCE,
                variants_table="present" if variants is not None else "absent",
                skipped_inputs=skipped, places=result)


def summary_lines(report):
    lines = [f"Festival variant table: {report['variants_table']}. Calendar: {report['calendar']['status']}. "
             f"Clock conflicts: {report['calendar']['clock_conflicts']}. Inputs skipped: {report['skipped_inputs']}."]
    for place in report["places"]:
        for item in place["contexts"]:
            context = item["context"]
            label = (f"event {context['event'] or '(unnamed)'}" if context["kind"] == "event"
                     else context["kind"])
            counts = ", ".join(f"{kind} at least {data['at_least']} present / {data['tracks']} tracks / "
                               f"{data['models']} models"
                               for kind, data in item["kinds"].items()) or "no agents"
            decor = _decor_label(item["decor"])
            lines.append(f"Place {place['base_map_id']} | {label} | calendar {item['calendar']['key']} | "
                         f"{item['sessions']} sessions | "
                         f"{item['frames']} samples | {counts} | {decor}"
                         + ("" if item["in_regular_baseline"] else " | kept out of the regular baseline"))
    return lines


def _decor_label(snapshots):
    """Each snapshot is the same place read again: never add them up.

    No snapshot means decor unknown, not zero decor.
    """
    if not snapshots:
        return "decor unknown (no snapshot)"
    readable = ("ok", "truncated")
    # A reading that failed or is unsupported reports 0 rows: that is not zero decor.
    counts = [d["context"] if d.get("context_status") in readable else
              d["native"] if d.get("native_status") in readable else None for d in snapshots]
    counts = [c for c in counts if type(c) is int]
    if not counts:
        return f"decor unreadable ({len(snapshots)} snapshots)"
    noun = "snapshot" if len(snapshots) == 1 else "snapshots"
    models = [d.get("models") for d in snapshots if type(d.get("models")) is int]
    shapes = f", {max(models)} models" if models else ""
    return f"decor props {max(counts)}{shapes} (largest of {len(snapshots)} {noun})"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("manifests", nargs="*")
    parser.add_argument("--home")
    parser.add_argument("--out")
    parser.add_argument("--allow-partial", action="store_true")
    parser.add_argument("--calendar", default=str(event_calendar.DEFAULT))
    args = parser.parse_args(argv)
    try:
        calendar = event_calendar.load(args.calendar)
    except (OSError, ValueError):
        print("Cannot read the event calendar.", file=sys.stderr)
        return 2
    if args.home:
        home = Path(args.home)
    elif os.environ.get("LOCALAPPDATA"):
        home = Path(os.environ["LOCALAPPDATA"]) / "GWWB"
    else:
        print("Give --home: no local data folder is known.", file=sys.stderr)
        return 2
    root = home / "sessions" / SOURCE
    paths = args.manifests or _manifests(root)
    report = build(paths, world_context.load(home), allow_partial=args.allow_partial, decor_root=root,
                   calendar=calendar)
    out = Path(args.out) if args.out else home / "reports" / "population.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = out.with_name(out.name + ".tmp")
    temp.write_bytes(json.dumps(report, sort_keys=True, indent=1, ensure_ascii=True).encode("ascii"))
    os.replace(temp, out)
    for line in summary_lines(report):
        print(line)
    print("Private report written. It holds game ids: keep it on this computer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
