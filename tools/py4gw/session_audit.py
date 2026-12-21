"""Read-only data quality audit of local world sessions. Prints counts only.

Usage:
  python -B tools/py4gw/session_audit.py [MANIFEST ...] [--home DIR] [--allow-partial] [--contributions]

Without MANIFEST it reads every saved session under
<home>/sessions/py4gw-reforged. <home> defaults to %LOCALAPPDATA%/GWWB.
With --contributions it reads the tester recordings that collect_shared.py
gathered under <home>/contributions instead.

It never writes, moves or rewrites a recording. The printed text holds counts,
shares and field names, never a model id, a position, a name or a path, so it
can be pasted into an issue after a read. Every figure below is an observation
of the file, except the two labelled as inferences:

- likely fragments: a track that starts within RESTART_MS and RESTART_UNITS of
  where an earlier track of the same kind and model ended in the same span.
  The world_book identity rule never links them; the audit only counts them.
- at least present: per model, the most tracks present together in one
  sample, summed over known models. A lower bound on individuals.

An unknown field is counted as unknown, never as zero or false.
"""
import argparse
from collections import Counter, defaultdict
import math
import os
from pathlib import Path
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from WorldBuilder.gwwb_world import world_props  # noqa: E402
from WorldBuilder.gwwb_world.world_schema import profile_fields, state_fields  # noqa: E402
from WorldBuilder.gwwb_world.world_store import load_session  # noqa: E402

SOURCE = "py4gw-reforged"
RESTART_MS = 10_000
RESTART_UNITS = 150.0
LATE_FACTOR = 1.5


def _share(part, whole):
    return f"{100 * part / whole:.0f}%" if whole else "-"


def _point(state):
    x, y = state.get("x"), state.get("y")
    return (x, y) if type(x) in (int, float) and type(y) in (int, float) else None


class _Track:
    __slots__ = ("kind", "model", "span", "first", "last", "start", "end", "samples", "planes", "revision")

    def __init__(self, track, t_ms, span):
        self.kind, self.model, self.span = track["kind"], track["model"], span
        self.first = self.last = t_ms
        self.start = self.end = _point(track["state"])
        self.samples, self.planes, self.revision = 0, set(), track.get("revision")

    def see(self, track, t_ms):
        self.last, self.samples = t_ms, self.samples + 1
        self.end = _point(track["state"]) or self.end
        plane = track["state"].get("plane")
        if plane is not None:
            self.planes.add(plane)
        if self.revision is None or (track.get("revision") or 0) > self.revision:
            self.revision = track.get("revision")


def _fragments(tracks):
    """Inference: count tracks that look like a restart of an earlier one."""
    ends, count = defaultdict(list), 0
    for track in sorted(tracks, key=lambda t: t.first):
        if track.model is not None and track.start is not None:
            for earlier in ends[track.kind, track.model, track.span]:
                if (0 < track.first - earlier.last <= RESTART_MS and earlier.end is not None
                        and math.dist(earlier.end, track.start) <= RESTART_UNITS):
                    count += 1
                    break
        ends[track.kind, track.model, track.span].append(track)
    return count


def audit_session(record, rows):
    spans = [r for r in rows if r.get("row") == "span"]
    frames = [r for r in rows if r.get("row") is None]
    result = dict(duration_ms=record.get("duration_ms"), spans=len(spans), frames=len(frames),
                  maps=len({s.get("map_id") for s in spans}),
                  breaks=dict(Counter(r.get("reason") for r in rows if r.get("row") == "break")),
                  events_modes=sorted({str((s.get("capabilities") or {}).get("events")) for s in spans}))
    interval = {s["span"]: s.get("interval_ms") for s in spans}
    steps, late, empty, no_self = [], 0, 0, 0
    previous = {}
    tracks, together = {}, defaultdict(Counter)
    counts = Counter(events=0, interactions=0, quests=0, risk_frames=0, left=0)
    unknown_state, seen_state = defaultdict(Counter), Counter()
    unknown_profile, seen_profile = defaultdict(Counter), Counter()
    for frame in frames:
        span, t_ms = frame["span"], frame["t_ms"]
        if span in previous:
            step = t_ms - previous[span]
            steps.append(step)
            late += bool(interval.get(span)) and step > LATE_FACTOR * interval[span]
        previous[span] = t_ms
        listed = frame.get("tracks") or []
        empty += not listed
        no_self += not any(t["kind"] == "self" for t in listed)
        for key in ("events", "interactions", "quests", "left"):
            counts[key] += len(frame.get(key) or ())
        counts["risk_frames"] += any(v is True for v in (frame.get("risks") or {}).values())
        per_model = Counter()
        for track in listed:
            item = tracks.get(track["id"])
            if item is None:
                item = tracks[track["id"]] = _Track(track, t_ms, span)
            item.see(track, t_ms)
            if track["model"] is not None:
                per_model[track["kind"], track["model"]] += 1
            kind = track["kind"]
            seen_state[kind] += 1
            for name in state_fields(kind):
                unknown_state[kind][name] += track["state"].get(name) is None
            if track.get("profile") is not None:
                seen_profile[kind] += 1
                for name in profile_fields(kind):
                    unknown_profile[kind][name] += track["profile"].get(name) is None
        for (kind, model), count in per_model.items():
            together[kind][model] = max(together[kind][model], count)
    kinds = {}
    by_kind = defaultdict(list)
    for item in tracks.values():
        by_kind[item.kind].append(item)
    for kind, items in sorted(by_kind.items()):
        lives = sorted(item.samples for item in items)
        kinds[kind] = dict(tracks=len(items), models=len({i.model for i in items} - {None}),
                           unknown_model=sum(i.model is None for i in items),
                           at_least=sum(together[kind].values()), likely_fragments=_fragments(items),
                           single_sample=sum(i.samples == 1 for i in items),
                           median_samples=statistics.median(lives),
                           multi_plane=sum(len(i.planes) > 1 for i in items))
    ordered = sorted(steps)
    result.update(
        cadence=dict(median_ms=statistics.median(ordered) if ordered else None,
                     max_ms=ordered[-1] if ordered else None, late=late, steps=len(ordered)),
        empty_frames=empty, frames_without_self=no_self, counts=dict(counts), kinds=kinds,
        unknown_state={k: dict(v) for k, v in unknown_state.items()}, seen_state=dict(seen_state),
        unknown_profile={k: dict(v) for k, v in unknown_profile.items()}, seen_profile=dict(seen_profile))
    return result


def audit_decor(snapshot):
    native, context = snapshot["native"], snapshot["context"]
    props = context.get("props") or []
    files = [row.get("file_id") for row in props]
    raw = [row.get("model_file_id") for row in props]
    agree = None
    if native.get("status") == "ok" and context.get("status") == "ok":
        pairs = list(zip(native.get("props") or [], props))
        agree = (len(native.get("props") or []) == len(props)
                 and all(a.get("x") == b.get("x") and a.get("y") == b.get("y") for a, b in pairs))
    return dict(native_status=native.get("status"), context_status=context.get("status"),
                native=native.get("count"), context=context.get("count"), positions_agree=agree,
                file_ids=len(set(files) - {None}), unknown_file_id=sum(f is None for f in files),
                model_file_ids=len(set(raw) - {None}), read_ms=snapshot.get("read_ms"))


def audit(paths, *, allow_partial=False, decor_root=None):
    sessions, skipped = [], 0
    for path in paths:
        try:
            record, rows = load_session(path, allow_partial=allow_partial)
        except (OSError, ValueError):
            skipped += 1
            continue
        sessions.append(audit_session(record, rows))
    decor = []
    if decor_root is not None:
        for path in world_props.list_snapshots(decor_root):
            try:
                decor.append(audit_decor(world_props.load(path)))
            except (OSError, ValueError, KeyError, TypeError):
                skipped += 1
    return dict(sessions=sessions, decor=decor, skipped_inputs=skipped)


def _merge(sessions, field):
    unknown, seen = defaultdict(Counter), Counter()
    for item in sessions:
        seen.update(item["seen_" + field])
        for kind, fields in item["unknown_" + field].items():
            unknown[kind].update(fields)
    return unknown, seen


def lines(report):
    out = [f"Sessions {len(report['sessions'])}. Decor snapshots {len(report['decor'])}. "
           f"Inputs skipped {report['skipped_inputs']}."]
    for number, item in enumerate(report["sessions"], 1):
        cadence = item["cadence"]
        minutes = item["duration_ms"] / 60000 if type(item["duration_ms"]) is int else None
        out.append(f"Session {number}: {'?' if minutes is None else f'{minutes:.1f}'} min | "
                   f"{item['maps']} maps | {item['spans']} spans | breaks {item['breaks']} | "
                   f"events mode {'/'.join(item['events_modes'])}")
        out.append(f"  samples {item['frames']} | step median {cadence['median_ms']} ms, max {cadence['max_ms']} ms,"
                   f" late {cadence['late']} | empty samples {item['empty_frames']} | "
                   f"samples without self {item['frames_without_self']} | events {item['counts']['events']} | "
                   f"interactions {item['counts']['interactions']} | quests {item['counts']['quests']} | "
                   f"samples with a risk {item['counts']['risk_frames']}")
        for kind, data in item["kinds"].items():
            out.append(f"  {kind}: {data['tracks']} tracks, at least {data['at_least']} present (lower bound), "
                       f"{data['likely_fragments']} likely fragments (inference), {data['models']} models, "
                       f"{data['unknown_model']} without model, {data['single_sample']} single-sample, "
                       f"median {data['median_samples']} samples, {data['multi_plane']} on several planes")
    for field in ("state", "profile"):
        unknown, seen = _merge(report["sessions"], field)
        out.append(f"Unknown {field} fields, share of observations:")
        for kind in sorted(seen):
            shares = [(name, count) for name, count in unknown[kind].items() if count]
            shares.sort(key=lambda pair: (-pair[1], pair[0]))
            text = ", ".join(f"{name} {_share(count, seen[kind])}" for name, count in shares) or "none"
            out.append(f"  {kind} ({seen[kind]}): {text}")
    for number, snap in enumerate(report["decor"], 1):
        out.append(f"Decor {number}: native {snap['native_status']} {snap['native']} | context "
                   f"{snap['context_status']} {snap['context']} | positions agree {snap['positions_agree']} | "
                   f"file ids {snap['file_ids']} ({snap['unknown_file_id']} unknown) | "
                   f"raw model_file_id values {snap['model_file_ids']}")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only quality audit of local GWWB world sessions.")
    parser.add_argument("manifests", nargs="*", help="manifest paths (default: every saved session)")
    parser.add_argument("--home", help="GWWB home (default: %%LOCALAPPDATA%%/GWWB)")
    parser.add_argument("--allow-partial", action="store_true", help="also read sessions that never closed")
    parser.add_argument("--contributions", action="store_true", help="read collected tester recordings")
    args = parser.parse_args(argv)
    home = Path(args.home) if args.home else Path(os.environ.get("LOCALAPPDATA", ".")) / "GWWB"
    if args.contributions:
        base = home / "contributions"
        roots = sorted(p / SOURCE for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")) \
            if base.is_dir() else []
    else:
        roots = [home / "sessions" / SOURCE]
    folders = ("saved", "partial") if args.allow_partial else ("saved",)
    paths = [Path(p) for p in args.manifests] or sorted(
        p for root in roots for folder in folders for p in (root / folder).glob("*.json") if len(p.stem) == 64)
    report = audit(paths, allow_partial=args.allow_partial, decor_root=roots[0] if len(roots) == 1 else None)
    for root in roots[1:] if len(roots) == 1 else roots:
        extra = audit([], decor_root=root)
        report["decor"] += extra["decor"]
        report["skipped_inputs"] += extra["skipped_inputs"]
    for line in lines(report):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
