"""Read one instant of a v4 recording without constructing the full atlas."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from WorldBuilder.gwwb_world.board import _read
from WorldBuilder.gwwb_world.profiles import require, uint
from WorldBuilder.gwwb_world.segments import inspect_visit
from WorldBuilder.gwwb_world.visit import MAX_BYTES


def snapshot(path, at_ms, window_ms=500):
    """State at the last measured instant, plus evidence in [at-window, at].

    Validate every segment including those after the requested instant. Keep
    only the latest visible set, current quests and the requested time window.
    """
    require(uint(at_ms) and uint(window_ms))
    path = Path(path)
    data = _read(path, MAX_BYTES)
    start = max(0, at_ms - window_ms)
    active, quests = {}, {}
    streams = dict(events=[], interactions=[], quests=[])
    observed = None
    risks = None

    def replay(frame):
        nonlocal active, observed, risks
        if frame["t_ms"] <= at_ms:
            observed = frame["t_ms"]
            next_active = {}
            for e in frame["entities"]:
                key = e["local_id"]
                profile = e["change"]["values"] if e["change"] else active[key]["profile"]
                next_active[key] = dict(local_id=key, model=e["model"], state=e["state"],
                                        profile=profile, checked_ms=e["checked_ms"], revision=e["revision"])
            active = next_active
            risks = {key: value for key, value in frame["window"].items() if key != "events"}
        # Events can precede the observation that delivers their window.
        for key in streams:
            rows = frame["window"]["events"] if key == "events" else frame[key]
            for row in rows:
                if key == "quests" and row["t_ms"] <= at_ms:
                    quests[row["quest"]] = row
                if start <= row["t_ms"] <= at_ms:
                    streams[key].append(row)

    visit = inspect_visit(data, path.parent, on_rich=replay, allow_partial=True)
    require(visit["version"] == 4 and at_ms <= visit["duration_ms"])
    return dict(sha256=sha256(data).hexdigest(), status=visit["status"], source=visit["source"],
                session=visit["session"], map_id=visit["map_id"], at_ms=at_ms,
                observed_ms=observed, entities=list(active.values()), risks=risks,
                quest_state=list(quests.values()), from_ms=start, **streams)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Relire une visite enrichie à un instant donné.")
    parser.add_argument("visit", type=Path)
    parser.add_argument("--at", type=int, required=True, help="Instant en millisecondes")
    parser.add_argument("--window", type=int, default=500, help="Historique en millisecondes")
    args = parser.parse_args()
    try:
        result = snapshot(args.visit, args.at, args.window)
    except (OSError, ValueError, TypeError):
        parser.exit(1, "Visite ou instant invalide. Aucun état restitué.\n")
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
