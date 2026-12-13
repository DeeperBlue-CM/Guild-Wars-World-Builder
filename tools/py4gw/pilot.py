"""Prepare an inert pilot or check a completed local board. No host dependency."""
import argparse
import json
from pathlib import Path
import re
import sys

# In the standalone kit, use exactly the modules shipped to the widget.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "Widgets" if (HERE / "Widgets").is_dir() else HERE))
from WorldBuilder.gwwb_world import _settings
from WorldBuilder.gwwb_world.board import _check_job, _check_path, _plan, _read
from WorldBuilder.gwwb_world.profiles import INDIRECT
from WorldBuilder.gwwb_world.reforged_conditions import VISUALS
from WorldBuilder.gwwb_world.reforged_equipment import SLOTS
from WorldBuilder.gwwb_world.segments import inspect_visit
from WorldBuilder.gwwb_world.visit import MAX_BYTES

SOURCE = "py4gw-reforged"
KEYS = ("map_id", "category", "context", "slot")
FILE_ERRORS = (OSError, ValueError, TypeError, RecursionError, OverflowError)


def prepare(folder, maps, *, local_names=False):
    """No installation, no active settings, no overwrite and no share address."""
    if (not maps or len(set(maps)) != len(maps) or type(local_names) is not bool):
        raise ValueError("Invalid pilot selection")
    jobs = [dict(zip(KEYS, _check_job((m, category, context, 1)))) for m in maps
            for context in (1, 2) for category in ("npc", "enemy")]
    plan = json.dumps(dict(version=1, jobs=jobs), indent=2).encode()
    if len(plan) > 1024 * 1024:
        raise ValueError("Plan too large")
    settings = dict(source=SOURCE, team_folder=None, quest_ids=[], local_names=local_names)
    # Requiring a new directory also prevents mixing generations of claims.
    folder.mkdir()
    with (folder / "plan.json").open("xb") as stream:
        stream.write(plan)
    with (folder / "settings.example.json").open("xb") as stream:
        stream.write(json.dumps(settings, indent=2).encode())
    return len(_plan(folder / "plan.json"))


def review(data, directory, job):
    """Stream checked frames. No names, model IDs, native IDs or raw data in output."""
    last = None
    stats = dict(samples=0, observations=0, profile_revisions=0, named_revisions=0,
                 max_interval_ms=None, actions=0, visual_hints=0, uncertain_windows=0,
                 source_losses=None)
    slots = dict.fromkeys(SLOTS, 0)
    effects = dict.fromkeys(INDIRECT, 0)

    def visit(frame):
        nonlocal last
        now = frame["t_ms"]
        if last is not None:
            stats["max_interval_ms"] = max(stats["max_interval_ms"] or 0, now - last)
        last = now
        stats["samples"] += 1
        stats["observations"] += len(frame["entities"])
        window = frame["window"]
        stats["uncertain_windows"] += int(any(window[k] for k in (
            "possibly_full", "competing_reader", "unsupported")))
        stats["actions"] += len(window["events"])
        stats["visual_hints"] += sum(e["code"] in (40, 41) and e["value"] in VISUALS
                                     for e in window["events"])
        for entity in frame["entities"]:
            if entity["change"]:
                stats["profile_revisions"] += 1
                profile = entity["change"]["values"]
                stats["named_revisions"] += int(profile["name_ref"] is not None)
                for field in slots:
                    slots[field] += int(profile[field] is not None)
            for field in effects:
                effects[field] += int(entity["state"][field] is True)

    record = inspect_visit(data, directory, job, SOURCE, on_rich=visit)
    if record["version"] != 4 or record["status"] != "complete" or not stats["observations"]:
        raise ValueError("Incomplete pilot")
    stats.update(duration_ms=record["duration_ms"], segments=len(record["segments"]),
                 slot_revisions=slots, positive_observations=effects)
    return stats


def report(folder):
    if not _check_path(folder, directory=True):
        raise ValueError("Missing pilot folder")
    plan = _plan(folder / "plan.json")
    if not plan:
        raise ValueError("Empty plan")
    directory = folder / SOURCE
    present = _check_path(directory, directory=True)
    records = []
    for index, job in enumerate(plan, 1):
        if job[1] not in ("npc", "enemy"):
            raise ValueError("Unexpected category")
        path = directory / ("-".join(map(str, job)) + ".json")
        row = dict(mission=index, category=job[1], status="missing")
        try:
            raw = _read(path, MAX_BYTES) if present else None
            if raw is not None:
                counts = review(raw, directory, job)
                interval = counts["max_interval_ms"]
                continuous = interval is not None and interval <= 1500
                row.update(status="verified" if continuous else "check_timing", **counts)
        except FILE_ERRORS:
            row["status"] = "invalid"
        records.append(row)
    # This is an integrity/coverage summary, never proof of host authenticity.
    return dict(planned=len(plan), verified=sum(r["status"] == "verified" for r in records),
                missions=records)


def _traces(home):
    """Count filenames only, across local Reforged destinations. Never recover."""
    groups = {"journal": {".jsonl": "journals", ".context": "context_only",
                          ".damaged": "damaged"},
              "pending": {".json": "pending"}, "partial": {".json": "partial"},
              "conflicts": {".json": "conflicts"}}
    counts = {key: 0 for group in groups.values() for key in group.values()}
    counts.update(destinations=0, atlases=0)
    parent = home / "visits" / SOURCE
    if _check_path(parent.parent, directory=True) and _check_path(parent, directory=True):
        for bucket in parent.iterdir():
            if not re.fullmatch("[0-9a-f]{20}", bucket.name) or not _check_path(bucket, directory=True):
                continue
            counts["destinations"] += 1
            counts["atlases"] += int(_check_path(bucket / "Atlas.html"))
            for name, suffixes in groups.items():
                folder = bucket / name
                if _check_path(folder, directory=True):
                    for entry in folder.iterdir():
                        key = suffixes.get(entry.suffix)
                        if key and _check_path(entry):
                            counts[key] += 1
    return counts


def diagnose(home):
    """Inspect an explicit private root, without starting the widget or following team_folder."""
    if (not home.is_absolute() or ".." in home.parts or home.drive.startswith("\\")
            or home == home.parent):
        raise ValueError("Expected a local absolute directory")
    for path in (*reversed(home.parents), home):
        if not _check_path(path, directory=True):
            raise ValueError("Missing directory")
    config = "missing"
    if _check_path(home / "settings.json"):
        try:
            source, team, *_ = _settings(home)
            config = "synthetic" if source != SOURCE else ("shared" if team else "local")
        except FILE_ERRORS:
            config = "invalid"
    traces = _traces(home)
    owner = _check_path(home / "owner.key")
    result = dict(settings=config, owner_marker=owner, traces=traces,
                  plan="shared_unchecked" if config == "shared" else "missing", deposits=None)
    board = home / "plans" / SOURCE
    if (config != "shared" and _check_path(board.parent, directory=True)
            and _check_path(board, directory=True) and _check_path(board / "plan.json")):
        try:
            rows = report(board)["missions"]
        except FILE_ERRORS:
            result["plan"] = "invalid"
        else:
            result["plan"] = "readable"
            result["deposits"] = {name: sum(row["status"] == name for row in rows)
                                  for name in ("verified", "check_timing", "invalid", "missing")}
    deposits = result["deposits"] or {}
    if deposits.get("invalid") or deposits.get("check_timing"):
        stage = "review_deposits"
    elif any(value for key, value in traces.items() if key not in ("destinations", "atlases")):
        stage = "local_traces"
    elif deposits.get("verified"):
        stage = "verified"
    elif traces["destinations"]:
        stage = "initialized"
    elif owner:
        stage = "owner_only"
    elif deposits:
        stage = "plan_only"
    else:
        stage = "no_evidence"
    return dict(result, stage=stage)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    new = sub.add_parser("prepare", help="Créer un dossier de préparation sans activer la collecte")
    new.add_argument("folder", type=Path)
    new.add_argument("--map-id", type=int, action="append", required=True, dest="maps")
    new.add_argument("--local-names", action="store_true", help="Libellés dans l’atlas privé")
    check = sub.add_parser("report", help="Relire le plan et ses visites locales sans écrire")
    check.add_argument("folder", type=Path)
    diagnostic = sub.add_parser("diagnose", help="Examiner une racine privée GWWB hors jeu")
    diagnostic.add_argument("home", type=Path, help="Chemin local absolu du dossier GWWB")
    args = parser.parse_args()
    try:
        if args.action == "prepare":
            n = prepare(args.folder, args.maps, local_names=args.local_names)
            print(f"{n} missions préparées. Aucune activation. Consulter PILOTE.md.")
            return 0
        if args.action == "diagnose":
            result = diagnose(args.home)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0 if result["settings"] == "local" and result["stage"] == "verified" else 2
        result = report(args.folder)
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0 if result["verified"] == result["planned"] else 2
    except FILE_ERRORS:
        print("Opération impossible. Vérifier la sélection, le dossier et le plan.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
