"""Count observed data and explicit gaps without estimating upstream losses."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from .analysis import _LIMITS, evidence_view
from .board import _read
from .visit import MAX_BYTES
from .segments import inspect_visit


def _metrics(visit, digest, gap_ms):
    samples = evidence_view(visit)["samples"]
    counts = dict(observations=0, empty_samples=0, unknown_z=0, unknown_plane=0,
                  unknown_model=0, samples_without_quest_data=0, unknown_quest_states=0,
                  dialogue_samples_without_selection=0, unsupported_source_samples=0)
    intervals = []
    previous = None
    for index, sample in enumerate(samples):
        counts["unsupported_source_samples"] += int(sample != visit["samples"][index])
        time = sample["t_ms"]
        if previous is not None and time == previous:
            intervals.append(dict(kind="tie", sample=index, start_ms=previous, end_ms=time))
        elif time - (previous or 0) > gap_ms:
            intervals.append(dict(kind="gap" if previous is not None else "before_first",
                                  sample=index, start_ms=previous or 0, end_ms=time))
        previous = time
        rows = sample["observations"]
        counts["observations"] += len(rows)
        counts["empty_samples"] += int(not rows)
        counts["samples_without_quest_data"] += int(sample.get("quests") is None)
        counts["unknown_quest_states"] += sum(q["state"] == "unknown" for q in sample.get("quests") or [])
        if visit["category"] == "dialogue" and rows and (sample.get("dialogue") or {}).get("selected") is None:
            counts["dialogue_samples_without_selection"] += 1
        for obs in rows:
            counts["unknown_z"] += int(obs["z"] is None)
            counts["unknown_plane"] += int(obs["plane"] is None)
            counts["unknown_model"] += int(obs["model_id"] is None)
    if visit["duration_ms"] - previous > gap_ms:
        intervals.append(dict(kind="after_last", sample=len(samples)-1,
                              start_ms=previous, end_ms=visit["duration_ms"]))
    return dict(sha256=digest, visit_version=visit["version"], source=visit["source"],
                map_id=visit["map_id"], context=visit["context"], slot=visit["slot"],
                category=visit["category"], duration_ms=visit["duration_ms"],
                samples=len(samples), interval_alerts=len(intervals), intervals=intervals,
                source_losses=None, **counts)


def quality_report(visits, digests, gap_ms):
    """Call only after validating the visits against their jobs and source."""
    rows = [_metrics(visit, digest, gap_ms)
            for visit, digest in zip(visits, digests, strict=True)]
    return dict(version=1, gap_ms=gap_ms, visits=rows,
                totals={key: sum(row[key] for row in rows) for key in
                        ("samples", "observations", "empty_samples", "interval_alerts")},
                source_losses=None)


def main():
    parser = argparse.ArgumentParser(description="Contrôle local d’une visite, y compris partielle.")
    parser.add_argument("visit", type=Path)
    path = parser.parse_args().visit
    try:
        data = _read(path, MAX_BYTES)
        visit = inspect_visit(data, path.parent, collect=True, allow_partial=True)
        result = quality_report([visit], [sha256(data).hexdigest()], _LIMITS["gap_ms"])
        if visit["version"] in (3, 4):
            result.update(status=visit["status"], segments=len(visit["segments"]))
    except (OSError, ValueError, TypeError, RecursionError, OverflowError):
        parser.exit(1, "Visite indisponible ou invalide. Aucun bilan produit.\n")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
