"""Assemble a self-contained offline atlas from one team's validated visits."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

from .analysis import analyze, evidence_view
from .board import _plan, _read
from .coverage import coverage_index
from .kryta_export import build_export
from .map_layers import layers
from .quality import quality_report
from .visit import MAX_BYTES, enrich_dialogues, validate_catalog
from .segments import inspect_visit

ASSETS = Path(__file__).parent / "atlas_ui"


def _write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    file = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".part")
    try:
        with file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(file.name, path)
    finally:
        Path(file.name).unlink(missing_ok=True)


def _for_browser(value):
    # Preserve exact integer references in JS even above Number.MAX_SAFE_INTEGER.
    if type(value) is int and abs(value) >= 2**53:
        return str(value)
    if isinstance(value, dict):
        return {key: _for_browser(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_for_browser(item) for item in value]
    return value


def render(payload):
    def asset(name):
        return (ASSETS / name).read_text(encoding="utf-8")

    content = json.dumps(_for_browser(payload), ensure_ascii=False, allow_nan=False,
                         separators=(",", ":"), sort_keys=True).replace("<", r"\u003c")
    page = asset("atlas.html").replace("/* STYLE */", asset("atlas.css") + "\n" + asset("rich.css"))
    page = page.replace("/* SCRIPT */", "\n".join(asset(name) for name in ("review.js", "rich.js", "atlas.js")))
    return page.replace("/* DATA */", content).encode("utf-8")


def build_board(root, source, output, catalog=None, *, review=None, baseline=None, maps=None,
                private_names=None):
    """No traversal of arbitrary files. Only planned, validated, completed visits."""
    root, output = Path(root), Path(output)
    if source not in ("synthetic", "py4gw-reforged") or output.suffix.lower() != ".html":
        raise ValueError("Invalid source or output")
    if catalog is not None:
        validate_catalog(catalog)
    if (review is not None and source != "synthetic") or (baseline is not None and review is None):
        raise ValueError("A synthetic review is required")
    directory = root / source
    if directory.is_symlink() or getattr(directory, "is_junction", lambda: False)():
        raise ValueError("Unexpected visit directory")
    jobs = _plan(root / "plan.json")
    visits, raw, digests, missing = [], [], [], []
    for job in jobs:
        path = directory / ("-".join(map(str, job)) + ".json")
        data = _read(path, MAX_BYTES)
        if data is None:
            missing.append(job)
            continue
        visit = inspect_visit(data, directory, job, source, collect=True)
        if visit["duration_ms"] >= 2**53 or any(
                abs(o[axis]) >= 2**53 for s in visit["samples"] for o in s["observations"]
                for axis in ("x", "y", "z") if o[axis] is not None):
            raise ValueError("Values outside the safe display range")
        if catalog and source == "py4gw-reforged":
            visit = enrich_dialogues(visit, catalog)
        raw.append(data)
        digests.append(hashlib.sha256(data).hexdigest())
        visits.append(visit)
    meshes = layers(maps, {j[0] for j in jobs})

    results = analyze(visits)
    review_scope = hashlib.sha256(json.dumps(
        [source, digests, results], sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()).hexdigest() if source == "synthetic" else None
    export = None
    if review is not None:
        package, report = build_export(raw, review, baseline)
        export = dict(report=report, package=package.decode("utf-8") if package else None,
                      map_id=review["map_id"])
    quality = quality_report(visits, digests, results["thresholds"]["gap_ms"])
    payload = dict(source=source, visits=[evidence_view(v) for v in visits],
                   digests=digests, meshes=meshes, missing=missing,
                   quality=quality, review_scope=review_scope, coverage=coverage_index(visits),
                   analysis=results, export=export, planned=len(jobs))
    if source == "py4gw-reforged":
        from .reforged_conditions import CONDITION_SKILLS, VISUALS
        payload["condition_skills"] = CONDITION_SKILLS.copy()
        payload["visual_hints"] = {str(code): list(options) for code, options in VISUALS.items()}
        # Labels belong to this private HTML only. Bind to the exact manifest
        # and observed reference, never to a model or another contributor.
        if private_names:
            labels = {}
            for digest, visit in zip(digests, visits):
                if digest not in private_names:
                    continue
                refs = {e["change"]["values"]["name_ref"] for f in visit.get("rich", ())
                        for e in f["entities"] if e["change"]}
                texts = {str(k): v for k, v in private_names[digest].items()
                         if type(k) is int and k in refs and type(v) is str and v.isprintable()
                         and 0 < len(v) <= 96 and v.strip() == v and not any(c in v for c in "%#<>{}[]")}
                if texts:
                    labels[digest] = texts
            if labels:
                payload["private_names"] = labels
    _write(output, render(payload))
    return payload


def main():
    parser = argparse.ArgumentParser(description="GWWB • Atlas hors ligne")
    parser.add_argument("board", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", choices=("synthetic", "py4gw-reforged"), default="synthetic")
    parser.add_argument("--review", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--maps", type=Path, help="Local GWMB exports with index.json")
    args = parser.parse_args()
    if args.baseline and not args.review:
        parser.error("--baseline requires --review")
    try:
        def unique(pairs):
            obj = dict(pairs)
            if len(obj) != len(pairs):
                raise ValueError("Duplicate key")
            return obj

        def required(path):
            data = _read(path, MAX_BYTES)
            if not data:
                raise ValueError("Missing or empty input")
            return data

        def document(path):
            return json.loads(required(path), object_pairs_hook=unique) if path else None

        payload = build_board(args.board, args.source, args.output, document(args.catalog),
                              review=document(args.review), maps=args.maps,
                              baseline=required(args.baseline) if args.baseline else None)
        print(f"Atlas OK • {len(payload['visits'])} visites")
    except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
        parser.exit(1, "Atlas non généré. Vérifier plan, visites, catalogue et décisions.\n")


if __name__ == "__main__":
    main()
