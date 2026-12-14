"""Deterministic splits by complete run, with retry grouping and leakage checks.

Rule: runs are grouped before any assignment. Two runs share a group when they
share a route group (retries of the same route), a source segment digest
(copied recordings) or an identical window content digest (near-duplicates).
Each group goes whole to one split, chosen from the salted digest of its key.
Windows inherit the split of their run, so no window can appear in two splits.
"""
from hashlib import sha256
import json

from . import DatasetError

SPLITS = ("train", "validation", "test")
RATIOS = (70, 15, 15)   # Percent buckets of the group digest.


class _Union:
    def __init__(self, items):
        self.parent = {i: i for i in items}

    def find(self, item):
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def join(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.parent[max(a, b)] = min(a, b)


def content_digest(observation, window, evidence_by_id):
    """Window content without identifiers or absolute times, used to find copies."""
    body = dict(observation={k: v for k, v in observation.items() if k not in ("window", "run", "decision_ms")},
                evidence=[{k: v for k, v in evidence_by_id[e].items()
                           if k not in ("evidence", "run", "window", "t_ms", "available_ms", "interval")}
                          for e in window["evidence"]],
                duration=window["end_ms"] - window["start_ms"])
    raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    return sha256(raw).hexdigest()


def _bucket(salt, key):
    return int(sha256(f"gwwb-d1-split|{salt}|{key}".encode()).hexdigest()[:8], 16) % 100


def assign(runs, windows, observations, evidence, sources, salt):
    """Return (split per run, groups). runs: run records with route group and source key."""
    keys = [r["run"] for r in runs]
    union = _Union(keys)
    by_group, by_segment, by_content = {}, {}, {}
    segments = {s["key"]: s["record"]["segments"] for s in sources}
    obs = {o["window"]: o for o in observations}
    ev = {e["evidence"]: e for e in evidence}
    reasons = {}
    for run in runs:
        for name, table, values in (("route_group", by_group, [run["group"]]),
                                    ("shared_segment", by_segment, segments[run["source"]])):
            for value in values:
                if value in table and union.find(table[value]) != union.find(run["run"]):
                    reasons.setdefault(name, 0)
                    reasons[name] += 1
                union.join(table.setdefault(value, run["run"]), run["run"])
    for window in windows:
        digest = content_digest(obs[window["observation"]], window, ev)
        other = by_content.setdefault(digest, window["run"])
        if union.find(other) != union.find(window["run"]):
            reasons["duplicate_window"] = reasons.get("duplicate_window", 0) + 1
        union.join(other, window["run"])
    members = {}
    for run in runs:
        members.setdefault(union.find(run["run"]), []).append(run)
    split_of, groups = {}, []
    for root in sorted(members):
        items = members[root]
        key = "+".join(sorted({r["group"] for r in items}))
        bucket = _bucket(salt, key)
        split = SPLITS[0] if bucket < RATIOS[0] else SPLITS[1] if bucket < RATIOS[0] + RATIOS[1] else SPLITS[2]
        for run in items:
            split_of[run["run"]] = split
        groups.append(dict(group=key, split=split, bucket=bucket, runs=sorted(r["run"] for r in items),
                           route_groups=sorted({r["group"] for r in items})))
    groups.sort(key=lambda g: g["group"])
    return split_of, groups, reasons


def _times(observation):
    """Every age in an observation. Negative ages would mean future information."""
    stack = [observation]
    while stack:
        item = stack.pop()
        if type(item) is dict:
            for key, value in item.items():
                if key in ("age_ms", "available_age_ms") and value is not None:
                    yield value
                else:
                    stack.append(value)
        elif type(item) is list:
            stack.extend(item)


FORBIDDEN_INPUT_KEYS = frozenset(("future", "evidence", "outcome", "outcome_label", "split", "termination"))


def check_leakage(runs, windows, observations, evidence, outcomes):
    """Raise DatasetError on any leakage. Return a summary of what was checked."""
    problems = []
    split_of = {r["run"]: r["split"] for r in runs}
    seen = {}
    for window in windows:
        if window["window"] in seen:
            problems.append("duplicate_window_id")
        seen[window["window"]] = window["split"]
        if window["split"] != split_of.get(window["run"]):
            problems.append("window_split_differs_from_run")
    groups = {}
    for run in runs:
        groups.setdefault(run["group"], set()).add(run["split"])
    if any(len(s) > 1 for s in groups.values()):
        problems.append("route_group_in_two_splits")
    obs = {o["window"]: o for o in observations}
    ev = {e["evidence"]: e for e in evidence}
    content = {}
    for window in windows:
        observation = obs.get(window["observation"])
        if observation is None:
            problems.append("missing_observation")
            continue
        digest = content_digest(observation, window, ev)
        content.setdefault(digest, set()).add(window["split"])
        if any(age < 0 for age in _times(observation)):
            problems.append("future_information_in_inputs")
        if observation["decision_ms"] != window["decision_ms"] or window["decision_ms"] > window["start_ms"]:
            problems.append("decision_after_window_start")
        stack = [observation]
        while stack:
            item = stack.pop()
            if type(item) is dict:
                if FORBIDDEN_INPUT_KEYS & set(item):
                    problems.append("label_or_outcome_in_inputs")
                stack.extend(item.values())
            elif type(item) is list:
                stack.extend(item)
        for event in observation["recent_events"]:
            if event["available_age_ms"] < 0 or event["age_ms"] < 0:
                problems.append("future_event_in_inputs")
        for key in window["evidence"]:
            if ev[key]["available_ms"] <= window["decision_ms"]:
                problems.append("evidence_available_before_decision")
        for key in window["future"]["evidence"]:
            if ev[key]["available_ms"] <= window["end_ms"]:
                problems.append("future_reference_not_in_future")
    if any(len(s) > 1 for s in content.values()):
        problems.append("duplicate_window_across_splits")
    if problems:
        raise DatasetError("Leakage check failed: " + ", ".join(sorted(set(problems))))
    return dict(passed=True, windows=len(windows), runs=len(runs), distinct_contents=len(content),
                checks=["one_split_per_window", "one_split_per_route_group", "no_cross_split_duplicate_content",
                        "no_negative_age_in_inputs", "no_labels_in_inputs", "evidence_after_decision",
                        "future_refs_after_window"])
