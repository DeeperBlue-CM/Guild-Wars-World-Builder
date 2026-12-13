"""Read-only synthetic campaign queue over an existing local GWWB plan."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import secrets
import sys

from visit_backup import SOURCE, _directory, _filename
from WorldBuilder.gwwb_world.board import Board, _check_job, _read, _unique_keys
from WorldBuilder.gwwb_world.segments import canonical, inspect_visit
from WorldBuilder.gwwb_world.visit import MAX_BYTES


def _require(ok):
    if not ok:
        raise ValueError("Invalid campaign catalog")


def _digest(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value)


def _catalog(raw, jobs):
    """Optional metadata. Closed fields prevent carrying participant names or paths."""
    doc = json.loads(raw, object_pairs_hook=_unique_keys)
    _require(type(doc) is dict and set(doc) == {"version", "objectives"}
             and type(doc["version"]) is int and doc["version"] == 1
             and type(doc["objectives"]) is list)
    rows = {}
    for row in doc["objectives"]:
        _require(type(row) is dict and set(row) == {
            "job", "campaign", "plane", "priority", "team", "review", "counterexamples"})
        _require(type(row["job"]) is list)
        key = _check_job(tuple(row["job"]))
        _require(key in jobs and key not in rows)
        for field in ("campaign", "plane", "team"):
            n = row[field]
            _require(n is None or (type(n) is int and 0 <= n < 2**31))
        _require(type(row["priority"]) is int and 1 <= row["priority"] <= 3)
        review = row["review"]
        if review is not None:
            _require(type(review) is dict and set(review) == {"sha256", "verdict"}
                     and _digest(review["sha256"]) and review["verdict"] in ("repeat", "retain"))
        refs = row["counterexamples"]
        _require(type(refs) is list and all(_digest(ref) for ref in refs)
                 and len(set(refs)) == len(refs))
        rows[key] = row
    return rows


def _evidence(path, job):
    """Compare measurements separately from file identity and session metadata."""
    data = _read(path, MAX_BYTES)
    shape = sha256()
    counts = dict(samples=0, observations=0, unknown_plane=0, unknown_model=0)

    def account(samples):
        for sample in samples:
            shape.update(canonical(sample) + b"\n")
            counts["samples"] += 1
            for item in sample["observations"]:
                counts["observations"] += 1
                counts["unknown_plane"] += int(item["plane"] is None)
                counts["unknown_model"] += int(item["model_id"] is None)

    def segment(_name, raw):
        part = json.loads(raw)
        if part["version"] == 3:
            account(part["samples"])
        else:
            for row in part["samples"]:
                shape.update(canonical(row) + b"\n")

    def rich(frame):
        counts["samples"] += 1
        for item in frame["entities"]:
            counts["observations"] += 1
            counts["unknown_plane"] += int(item["state"]["plane"] is None)
            counts["unknown_model"] += int(item["model"] is None)

    record = inspect_visit(data, path.parent, job, SOURCE, on_segment=segment, on_rich=rich)
    if record["version"] < 3:
        account(record["samples"])
    return dict(sha256=sha256(data).hexdigest(), visit_version=record["version"],
                end=record.get("status", "unknown"), source_losses=None,
                independent=None, **counts), shape.digest()


def campaign(board, catalog=None):
    """Read a quiescent synthetic board. Never reserve a job or reveal its owner."""
    root = _directory(board)
    # An ephemeral observer never asks for an operator key. Publish no generation.
    jobs, _ = Board(root, secrets.token_hex(16), SOURCE).snapshot()
    meta = {}
    if catalog is not None:
        path = Path(catalog)
        raw = _read(_directory(path.parent) / path.name, 1024 * 1024)
        _require(raw)
        meta = _catalog(raw, jobs)
    objectives, seen, known = [], {}, set()
    for job, state in jobs.items():
        extra = meta.get(job, {})
        row = dict(job=list(job), state="busy" if state == "mine" else state,
                   campaign=extra.get("campaign"), plane=extra.get("plane"),
                   priority=extra.get("priority", 2), team=extra.get("team"),
                   review="pending", counterexamples=[], unresolved_counterexamples=[],
                   evidence=None, same_measurements_as=None)
        objectives.append(row)
        if state != "submitted":
            continue
        try:
            evidence, shape = _evidence(root / SOURCE / _filename(job), job)
        except (OSError, ValueError, TypeError, RecursionError, OverflowError):
            row["state"] = "damaged"
            continue
        digest = evidence["sha256"]
        row["evidence"] = evidence
        known.add(digest)
        fingerprint = (job[:3], shape)
        row["same_measurements_as"] = seen.get(fingerprint)
        seen.setdefault(fingerprint, digest)
    for row in objectives:
        extra = meta.get(tuple(row["job"]), {})
        for digest in extra.get("counterexamples", []):
            field = "counterexamples" if digest in known else "unresolved_counterexamples"
            row[field].append(digest)
        review = extra.get("review")
        if review:
            actual = (row["evidence"] or {}).get("sha256")
            row["review"] = review["verdict"] if actual == review["sha256"] else "stale"
    objectives.sort(key=lambda row: row["priority"])  # stable plan order within a priority
    return dict(version=1, source=SOURCE, objectives=objectives,
                open_jobs=[r["job"] for r in objectives if r["state"] == "open"],
                review_jobs=[r["job"] for r in objectives if r["state"] == "damaged"
                             or r["review"] in ("repeat", "stale")
                             or r["unresolved_counterexamples"] or r["counterexamples"]
                             or r["same_measurements_as"] or (r["evidence"] and r["review"] == "pending")],
                submitted=sum(r["state"] == "submitted" for r in objectives),
                distinct_measurements=len(seen), coverage_denominator=None)


def main(argv=None):
    parser = argparse.ArgumentParser(description="File de missions locale sur plan synthétique au repos.")
    parser.add_argument("board", type=Path)
    parser.add_argument("--catalog", type=Path)
    args = parser.parse_args(argv)
    try:
        result = campaign(args.board, args.catalog)
    except (OSError, ValueError, RecursionError, OverflowError, TypeError):
        print("Plan ou catalogue de missions illisible.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
