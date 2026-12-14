"""Deterministic export: canonical JSON Lines plus a manifest with the digest of every file.

The same sessions, routes and salt give byte-identical output. Nothing in the
output depends on wall-clock time, input file names or the output location.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil

from . import DATASET_FORMAT, DATASET_VERSION, EXTRACTOR, DatasetError
from . import extract as extractor
from . import privacy, quality, reader, splits
from .runs import route_digest

JSONL = ("runs.jsonl", "spans.jsonl", "tracks.jsonl", "windows.jsonl", "observations.jsonl",
         "actions.jsonl", "outcomes.jsonl")
JSON = ("splits.json", "quality.json")
TEXT = ("timeline.txt",)
OUTPUTS = JSONL + JSON + TEXT
MANIFEST = "manifest.json"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=True).encode("ascii")


def jsonl(records):
    return b"".join(canonical(r) + b"\n" for r in records)


def _timeline(runs, windows, outcomes, evidence):
    lines = ["GWWB dataset D1 timeline. Times are session-relative milliseconds.",
             "Synthetic fictional data when the run says fictional=true. No names, no commands.", ""]
    by_run = {}
    for o in outcomes:
        by_run.setdefault(o["run"], []).append(o)
    stages = {}
    for e in evidence:
        stages.setdefault(e["window"], []).append(e)
    for run in runs:
        lines.append(f"run {run['run']} source {run['source']} route {run['route']} fictional={str(run['fictional']).lower()}"
                     f" outcome={run['outcome']} complete={str(run['complete']).lower()} split={run['split']}")
        lines.append(f"  start {run['start_ms']} ({run['start_evidence']}) end {run['end_ms']}"
                     f" termination={run['termination']['reason']} maps={','.join(str(m) for m in run['maps'])}")
        for o in by_run.get(run["run"], []):
            detail = " ".join(f"{k}={o[k]}" for k in ("checkpoint", "state", "reason", "to_map", "outcome_label")
                              if o.get(k) is not None)
            lines.append(f"  {o['t_ms']:>7} {o['type']} {detail}".rstrip())
        for w in windows:
            if w["run"] != run["run"]:
                continue
            items = stages.get(w["window"], [])
            text = " ".join(f"{e['stage']}:{e['type'] if e['stage'] != 'state_change' else e['field']}" for e in items)
            empty = f" empty={w['empty_interval']}" if w["empty_interval"] else ""
            repeat = " repeated" if w["repeated_observation"] else ""
            lines.append(f"  {w['window'][-5:]} {w['start_ms']:>6}-{w['end_ms']:<6} span {w['span']}"
                         f" channel={w['event_channel']}{empty}{repeat} {text}".rstrip())
        lines.append("")
    return ("\n".join(lines).rstrip("\n") + "\n").encode("ascii")


def assemble(paths, *, routes=None, salt=extractor.DEFAULT_SALT, allow_partial=False):
    """Build every record and file body in memory. Returns (files dict, manifest dict)."""
    dataset = extractor.extract(paths, routes=routes, salt=salt, allow_partial=allow_partial)
    episodes = dataset["episodes"]
    runs = [extractor.run_record(e) for e in episodes]
    windows = [w for e in episodes for w in e.windows]
    observations = [o for e in episodes for o in e.observations]
    evidence = [x for e in episodes for x in e.evidence]
    outcomes = [o for e in episodes for o in e.outcomes]
    tracks = [t for e in episodes for t in sorted(e.tracks.values(), key=lambda t: t["track"])]
    split_of, groups, reasons = splits.assign(runs, windows, observations, evidence, dataset["sources"], salt)
    for run in runs:
        run["split"] = split_of[run["run"]]
    for window in windows:
        window["split"] = split_of[window["run"]]
    leakage = splits.check_leakage(runs, windows, observations, evidence, outcomes)
    report = quality.report(dataset, runs, windows, observations, evidence, tracks, episodes)
    split_record = dict(rule="complete runs grouped by route group, shared segment and duplicate window content; "
                             "each group goes whole to one split from a salted digest",
                        ratios=dict(zip(splits.SPLITS, splits.RATIOS)), groups=groups,
                        merge_reasons=dict(sorted(reasons.items())),
                        counts={s: dict(runs=sum(r["split"] == s for r in runs),
                                        windows=sum(w["split"] == s for w in windows)) for s in splits.SPLITS},
                        leakage=leakage, normalization="none_fitted")
    bodies = {
        "runs.jsonl": runs, "spans.jsonl": dataset["spans"], "tracks.jsonl": tracks, "windows.jsonl": windows,
        "observations.jsonl": observations, "actions.jsonl": evidence, "outcomes.jsonl": outcomes,
    }
    forbidden = [s["record"]["session"] for s in dataset["sources"]]
    forbidden += privacy.local_literals(str(Path(p).resolve()) for p in paths)
    for name, records in bodies.items():
        for record in records:
            privacy.check_record(record, forbidden, where=name)
    privacy.check_record(split_record, forbidden, where="splits.json")
    privacy.check_record(report, forbidden, where="quality.json")
    files = {name: jsonl(records) for name, records in bodies.items()}
    files["splits.json"] = canonical(split_record) + b"\n"
    files["quality.json"] = canonical(report) + b"\n"
    files["timeline.txt"] = _timeline(runs, windows, outcomes, evidence)
    for name, raw in files.items():
        privacy.check_bytes(raw, forbidden, where=name)
    manifest = dict(
        format=DATASET_FORMAT, version=DATASET_VERSION, milestone="D1", extractor=EXTRACTOR,
        features=dict(version=extractor.FEATURES["version"], sha256=extractor.features_digest(),
                      definition=extractor.FEATURES),
        reader=reader.provenance(),
        routes=[dict(route=r["route"], sha256=route_digest(r), definition=r) for r in dataset["routes"]],
        salt_sha256=sha256(salt.encode("utf-8")).hexdigest(),
        annotation=None, sampling="every_consecutive_frame_pair_of_a_window_chain",
        sources=[dict(source=s["key"], manifest_sha256=s["digest"], segments=s["record"]["segments"],
                      status=s["record"]["status"], origin=s["record"]["source"],
                      duration_ms=s["record"]["duration_ms"]) for s in dataset["sources"]],
        outputs={name: dict(sha256=sha256(raw).hexdigest(), bytes=len(raw),
                            records=(raw.count(b"\n") if name in JSONL else None))
                 for name, raw in sorted(files.items())},
        counts=dict(runs=len(runs), windows=len(windows), observations=len(observations), evidence=len(evidence),
                    outcomes=len(outcomes), tracks=len(tracks), spans=len(dataset["spans"])),
        leakage="passed", privacy="passed", commands="not_recorded",
        fictional=all(r["fictional"] for r in dataset["routes"])
        and all(s["record"]["source"] == "synthetic" for s in dataset["sources"]),
    )
    privacy.check_record(manifest, forbidden, where=MANIFEST)
    files[MANIFEST] = canonical(manifest) + b"\n"
    privacy.check_bytes(files[MANIFEST], forbidden, where=MANIFEST)
    return files, manifest


def _is_dataset(folder):
    try:
        record = json.loads((folder / MANIFEST).read_bytes())
        return type(record) is dict and record.get("format") == DATASET_FORMAT
    except (OSError, ValueError):
        return False


def write(files, out):
    """Write to a sibling temporary folder, then replace a previous dataset (never other content)."""
    out = Path(out)
    if out.exists() and not out.is_dir():
        raise DatasetError("Output is not a folder")
    if out.is_dir() and any(out.iterdir()) and not _is_dataset(out):
        raise DatasetError("Output folder is not empty and holds no dataset")
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = out.parent / f".{out.name}.partial-{os.getpid()}"
    if temp.exists():
        shutil.rmtree(temp)
    temp.mkdir()
    try:
        for name in sorted(files):
            with (temp / name).open("xb") as stream:
                stream.write(files[name])
                stream.flush()
                os.fsync(stream.fileno())
        if out.exists():
            shutil.rmtree(out)
        os.replace(temp, out)
    except BaseException:
        shutil.rmtree(temp, ignore_errors=True)
        raise
    return out / MANIFEST


def build(paths, out, *, routes=None, salt=extractor.DEFAULT_SALT, allow_partial=False):
    files, manifest = assemble(paths, routes=routes, salt=salt, allow_partial=allow_partial)
    return write(files, out), manifest


def verify(out):
    """Check that a dataset folder holds exactly the manifest's files with matching digests."""
    out = Path(out)
    try:
        manifest = json.loads((out / MANIFEST).read_bytes())
        outputs = manifest["outputs"]
    except (OSError, ValueError, KeyError, TypeError):
        raise DatasetError("Unreadable dataset manifest") from None
    present = sorted(p.name for p in out.iterdir())
    if present != sorted([*outputs, MANIFEST]):
        raise DatasetError("Dataset files differ from the manifest")
    for name, item in outputs.items():
        raw = (out / name).read_bytes()
        if sha256(raw).hexdigest() != item["sha256"] or len(raw) != item["bytes"]:
            raise DatasetError("Dataset file digest mismatch")
    return manifest
