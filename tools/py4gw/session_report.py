"""Aggregate report for one saved world session, safe to paste in a review.

Usage: python -B tools/py4gw/session_report.py <manifest.json> [--partial]

The report holds counts and rates only: no names, name references, model ids,
coordinates, file paths or session ids. Unknown values are counted as unknown,
never as zero. It reads the session offline and changes nothing.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from WorldBuilder.gwwb_world.world_store import load_session  # noqa: E402

# Profile fields that would identify a person or need review are summarised as known/unknown only.
_GAP_BINS = ((0, "0"), (400, "<400"), (600, "400-599"), (1000, "600-999"), (2000, "1000-1999"))


def _bin(gap):
    for limit, label in _GAP_BINS[1:]:
        if gap < limit:
            return label
    return ">=2000"


def _known(value):
    if value is None:
        return False
    if type(value) is list:
        return any(item is not None for item in value)
    return True


def report(record, rows):
    spans, breaks, intervals = [], Counter(), Counter()
    kinds = defaultdict(lambda: dict(tracks=set(), observations=0, peak=0, state=Counter(),
                                     state_seen=Counter(), profile=Counter(), profile_seen=Counter(),
                                     planes=Counter()))
    events, risks, roles = Counter(), Counter(), Counter()
    frames = self_frames = 0
    last_t = None
    current = None
    for row in rows:
        kind_of_row = row.get("row")
        if kind_of_row == "span":
            current = dict(span=row["span"], map_known=row.get("map_id") is not None,
                           start_ms=row["t_ms"], interval_ms=row.get("interval_ms"),
                           compass=(row.get("capabilities") or {}).get("compass", {}).get("status"),
                           events_mode=(row.get("capabilities") or {}).get("events"), frames=0)
            spans.append(current)
            last_t = None
            continue
        if kind_of_row == "break":
            breaks[row.get("reason") or row.get("end") or "unknown"] += 1
            if current is not None:
                current["end_ms"] = row["t_ms"]
                current["end"] = row.get("reason") or row.get("end")
            last_t = None
            continue
        frames += 1
        if current is not None:
            current["frames"] += 1
        t = row["t_ms"]
        if last_t is not None:
            intervals[_bin(t - last_t)] += 1
        last_t = t
        visible = Counter()
        for track in row.get("tracks", []):
            kind = track["kind"]
            stats = kinds[kind]
            stats["tracks"].add(track["id"])
            stats["observations"] += 1
            visible[kind] += 1
            for field, value in track["state"].items():
                stats["state_seen"][field] += 1
                if _known(value):
                    stats["state"][field] += 1
            for field, value in track["profile"].items():
                stats["profile_seen"][field] += 1
                if _known(value):
                    stats["profile"][field] += 1
            plane = track["state"].get("plane")
            stats["planes"]["unknown" if plane is None else "0" if plane == 0 else "nonzero"] += 1
            if kind == "ally":
                roles[track["profile"].get("role") or "unknown"] += 1
        if visible.get("self"):
            self_frames += 1
        for kind, count in visible.items():
            kinds[kind]["peak"] = max(kinds[kind]["peak"], count)
        for event in row.get("events", []):
            events[str(event.get("code") if type(event) is dict else event[0] if event else "unknown")] += 1
        for risk in row.get("risks", []):
            risks[risk if type(risk) is str else json.dumps(risk, sort_keys=True)[:40]] += 1

    def rates(known, seen):
        return {field: round(known[field] / seen[field], 3) for field in sorted(seen)}

    return dict(
        format=record.get("format"), version=record.get("version"), source=record.get("source"),
        status=record.get("status"), duration_ms=record.get("duration_ms"), frames=frames,
        self_present_share=round(self_frames / frames, 3) if frames else None,
        spans=[{key: value for key, value in span.items()} for span in spans],
        breaks=dict(breaks), sample_gaps_ms=dict(intervals), events_by_code=dict(sorted(events.items())),
        risks=dict(risks), ally_roles_in_observations=dict(roles),
        kinds={kind: dict(tracks=len(stats["tracks"]), observations=stats["observations"],
                          peak_visible=stats["peak"], planes=dict(stats["planes"]),
                          known_state_share=rates(stats["state"], stats["state_seen"]),
                          known_profile_share=rates(stats["profile"], stats["profile_seen"]))
               for kind, stats in sorted(kinds.items())},
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("manifest")
    parser.add_argument("--partial", action="store_true", help="also read an incomplete recording")
    args = parser.parse_args(argv)
    try:
        record, rows = load_session(args.manifest, allow_partial=args.partial)
    except (OSError, ValueError):
        print("Invalid or unreadable session. Use --partial for an incomplete recording.", file=sys.stderr)
        return 2
    print(json.dumps(report(record, rows), indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
