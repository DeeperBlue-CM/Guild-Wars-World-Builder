"""Population by place and season, from local world sessions. Private output.

Usage:
  python -B tools/py4gw/population_report.py [MANIFEST ...] [--home DIR] [--out FILE] [--allow-partial]

Without MANIFEST it reads every saved and partial session under
<home>/sessions/py4gw-reforged. <home> defaults to %LOCALAPPDATA%/GWWB.

Each map is classified with the host's festival variant table copied by the
widget to <home>/host/map-variants.json (see world_context). Observations made
on a festival variant (for example a Wintersday outpost) are kept in their own
context and never added to the regular population of the same place. Without
the table every context is "unknown": nothing is assumed regular.

The JSON written to --out holds model ids and decor counts taken from the game:
it stays on this computer. The text printed to the terminal holds counts only.
"""
import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from WorldBuilder.gwwb_world import world_context, world_props  # noqa: E402
from WorldBuilder.gwwb_world.world_store import load_session  # noqa: E402

FORMAT = "gwwb-population"
VERSION = 1
SOURCE = "py4gw-reforged"
POPULATION_KINDS = ("npc_minipet", "neutral", "enemy", "ally", "gadget", "item", "spirit_pet", "minion")


def _manifests(root):
    found = []
    for status in ("saved", "partial"):
        folder = Path(root) / status
        if folder.is_dir():
            found += [path for path in sorted(folder.glob("*.json")) if len(path.stem) == 64]
    return found


def _context_key(context):
    return (context["kind"], context["event"] or "")


def build(paths, variants, *, allow_partial=False, decor_root=None):
    places = defaultdict(lambda: defaultdict(lambda: dict(map_ids=set(), sessions=set(), frames=0, duration_ms=0,
                                                         context=None, kinds=defaultdict(dict), decor=[])))
    skipped = 0
    for path in paths:
        partial = Path(path).parent.name == "partial"
        try:
            record, rows = load_session(path, allow_partial=allow_partial or partial)
        except (OSError, ValueError):
            skipped += 1
            continue
        span_map = span_start = None
        for row in rows:
            kind = row.get("row")
            if kind == "span":
                span_map, span_start = row.get("map_id"), row["t_ms"]
                continue
            context = world_context.classify(span_map, variants)
            base = context["base_map_id"] if context["base_map_id"] is not None else span_map
            entry = places[base][_context_key(context)]
            entry["context"] = context
            if span_map is not None:
                entry["map_ids"].add(span_map)
            entry["sessions"].add(record["session"])
            if kind == "break":
                entry["duration_ms"] += max(0, row["t_ms"] - (span_start or 0))
                continue
            entry["frames"] += 1
            for track in row.get("tracks", ()):
                if track["kind"] not in POPULATION_KINDS:
                    continue
                models = entry["kinds"][track["kind"]]
                item = models.setdefault(track["model"], dict(tracks=set(), observations=0))
                item["tracks"].add((record["session"], track["id"]))
                item["observations"] += 1
    if decor_root is not None:
        for path in world_props.list_snapshots(decor_root):
            try:
                snap = world_props.load(path)
            except (OSError, ValueError):
                skipped += 1
                continue
            context = world_context.classify(snap["map_id"], variants)
            base = context["base_map_id"] if context["base_map_id"] is not None else snap["map_id"]
            entry = places[base][_context_key(context)]
            entry["context"] = context
            entry["map_ids"].add(snap["map_id"])
            entry["decor"].append(dict(map_id=snap["map_id"], native=snap["native"]["count"],
                                       native_status=snap["native"]["status"], context=snap["context"]["count"],
                                       context_status=snap["context"]["status"]))
    return _finish(places, variants, skipped)


def _finish(places, variants, skipped):
    result = []
    for base in sorted(places, key=lambda value: (value is None, value or 0)):
        contexts = []
        regular_models = set()
        for key, entry in places[base].items():
            if key[0] == "regular":
                for models in entry["kinds"].values():
                    regular_models.update(model for model in models if model is not None)
        for key in sorted(places[base]):
            entry = places[base][key]
            kinds = {}
            for kind, models in sorted(entry["kinds"].items()):
                rows = [dict(model=model, tracks=len(item["tracks"]), observations=item["observations"])
                        for model, item in models.items()]
                rows.sort(key=lambda row: (row["model"] is None, row["model"] or 0))
                kinds[kind] = dict(tracks=sum(row["tracks"] for row in rows),
                                   models=sum(row["model"] is not None for row in rows),
                                   unknown_model_tracks=sum(row["tracks"] for row in rows if row["model"] is None),
                                   by_model=rows)
            item = dict(context=entry["context"], map_ids=sorted(entry["map_ids"]), sessions=len(entry["sessions"]),
                        frames=entry["frames"], duration_ms=entry["duration_ms"], kinds=kinds,
                        decor=sorted(entry["decor"], key=lambda d: (d["map_id"], d["native"], d["context"])),
                        in_regular_baseline=key[0] == "regular")
            if key[0] == "event":
                seen = {row["model"] for kind in kinds.values() for row in kind["by_model"] if row["model"] is not None}
                # An inference, never a fact: absence from regular sessions is not proof.
                item["not_seen_in_regular"] = dict(
                    basis="no regular session of this place saw these models" if regular_models
                    else "no regular session of this place yet",
                    models=sorted(seen - regular_models) if regular_models else None)
            contexts.append(item)
        result.append(dict(base_map_id=base, contexts=contexts))
    return dict(format=FORMAT, version=VERSION, source=SOURCE,
                variants_table="present" if variants is not None else "absent",
                skipped_inputs=skipped, places=result)


def summary_lines(report):
    lines = [f"Festival variant table: {report['variants_table']}. Inputs skipped: {report['skipped_inputs']}."]
    for place in report["places"]:
        for item in place["contexts"]:
            context = item["context"]
            label = (f"event {context['event'] or '(unnamed)'}" if context["kind"] == "event"
                     else context["kind"])
            counts = ", ".join(f"{kind} {data['tracks']} tracks / {data['models']} models"
                               for kind, data in item["kinds"].items()) or "no agents"
            decor = sum(d["context"] or d["native"] for d in item["decor"])
            lines.append(f"Place {place['base_map_id']} | {label} | {item['sessions']} sessions | "
                         f"{item['frames']} samples | {counts} | decor props {decor}"
                         + ("" if item["in_regular_baseline"] else " | kept out of the regular baseline"))
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("manifests", nargs="*")
    parser.add_argument("--home")
    parser.add_argument("--out")
    parser.add_argument("--allow-partial", action="store_true")
    args = parser.parse_args(argv)
    if args.home:
        home = Path(args.home)
    elif os.environ.get("LOCALAPPDATA"):
        home = Path(os.environ["LOCALAPPDATA"]) / "GWWB"
    else:
        print("Give --home: no local data folder is known.", file=sys.stderr)
        return 2
    root = home / "sessions" / SOURCE
    paths = args.manifests or _manifests(root)
    report = build(paths, world_context.load(home), allow_partial=args.allow_partial, decor_root=root)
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
