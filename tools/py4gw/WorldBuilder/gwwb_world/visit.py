"""Closed v1/v2 visit formats. No host dependency or free text from the host."""

from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import unicodedata

MAX_BYTES = 16 * 1024 * 1024
_JOB = ("map_id", "category", "context", "slot")
_HEADER = {"version", "source", *_JOB, "duration_ms", "samples"}
_OBSERVATION = {"local_id", "model_id", "x", "y", "z", "plane", "dialogue_ref"}
_INVALID = "Invalid visit"
CATEGORIES = ("npc", "gadget", "dialogue", "enemy")


def _uint(value, minimum=0):
    return type(value) is int and minimum <= value < 2**64


def _require(condition):
    if not condition:
        raise ValueError(_INVALID)


def _check_job(job, source):
    _require(type(job) is tuple and len(job) == 4)
    map_id, category, context, slot = job
    for value in (map_id, context, slot):
        _require(type(value) is int and 1 <= value <= 2_147_483_647)
    _require(type(category) is str and category in CATEGORIES)
    _require(type(source) is str and source in ("synthetic", "py4gw-reforged"))


def _check_fields(record, fields):
    _require(type(record) is dict and all(type(key) is str for key in record))
    _require(record.keys() == fields)


def _check_observation(obs, dialogue, seen):
    _check_fields(obs, _OBSERVATION)
    local_id = obs["local_id"]
    _require(_uint(local_id, 1) and local_id not in seen)
    seen.add(local_id)
    model = obs["model_id"]
    _require(model is None or _uint(model, 1))
    plane = obs["plane"]
    _require(plane is None or _uint(plane))
    ref = obs["dialogue_ref"]
    if dialogue:
        _require(_uint(ref, 1))
    else:
        _require(ref is None)
    for axis in ("x", "y", "z"):
        value = obs[axis]
        if axis == "z" and value is None:
            continue
        _require(type(value) in (int, float) and math.isfinite(value))


def _check_text(value, allowed):
    if value is not None:
        _require(allowed and type(value) is str and 0 < len(value) <= 4096 and value.strip()
                 and not any(unicodedata.category(c) in ("Cc", "Cs") for c in value))


def _check_dialogue(record, *, catalog=False, text_allowed=False):
    keys = {"id", "text", "choices"}
    _check_fields(record, keys if catalog else keys | {"selected"})
    _require(_uint(record["id"], 1))
    _check_text(record["text"], text_allowed)
    _require(type(record["choices"]) is list)
    seen = set()
    for choice in record["choices"]:
        _check_fields(choice, {"id", "text"})
        _require(_uint(choice["id"], 1) and choice["id"] not in seen)
        seen.add(choice["id"])
        _check_text(choice["text"], text_allowed)
    if not catalog:
        selected = record["selected"]
        _require(selected is None or (_uint(selected, 1) and selected in seen))


def validate_catalog(catalog):
    """Local review input only. Scope each choice label to its parent dialogue."""
    _require(type(catalog) is list)
    seen = set()
    for entry in catalog:
        _check_dialogue(entry, catalog=True, text_allowed=True)
        _require(entry["id"] not in seen)
        seen.add(entry["id"])


def enrich_dialogues(visit, catalog):
    """Return a display copy of a validated visit. Never add unobserved choices."""
    validate_catalog(catalog)
    index = {entry["id"]: entry for entry in catalog}
    result = deepcopy(visit)
    for sample in result["samples"]:
        dialog = sample.get("dialogue")
        if dialog is None or dialog["id"] not in index:
            continue
        entry = index[dialog["id"]]
        if dialog["text"] is None:
            dialog["text"] = entry["text"]
        labels = {item["id"]: item["text"] for item in entry["choices"]}
        for choice in dialog["choices"]:
            if choice["text"] is None:
                choice["text"] = labels.get(choice["id"])
    return result


def _check_context(sample, dialogue, synthetic):
    quests = sample["quests"]
    if quests is not None:
        _require(type(quests) is list)
        seen = set()
        for quest in quests:
            _check_fields(quest, {"id", "state"})
            _require(_uint(quest["id"], 1) and quest["id"] not in seen)
            seen.add(quest["id"])
            _require(type(quest["state"]) is str
                     and quest["state"] in ("active", "completed", "absent", "unknown"))
    record = sample["dialogue"]
    if record is not None:
        _check_dialogue(record, text_allowed=synthetic)
        _require(dialogue and any(obs["dialogue_ref"] == record["id"] for obs in sample["observations"]))


def _validate_record(visit, *, allow_empty=False):
    _check_fields(visit, _HEADER)
    version = visit["version"]
    _require(type(version) is int and version in (1, 2))
    _require(version == 2 or visit["category"] != "enemy")
    _check_job(tuple(visit[key] for key in _JOB), visit["source"])
    duration, samples = visit["duration_ms"], visit["samples"]
    _require(_uint(duration))
    _require(type(samples) is list and samples)
    dialogue = visit["category"] == "dialogue"
    previous = 0
    observed = False
    fields = {"t_ms", "observations"}
    if version == 2:
        fields.update(("quests", "dialogue"))
    for sample in samples:
        _check_fields(sample, fields)
        time = sample["t_ms"]
        _require(type(time) is int and previous <= time <= duration)
        previous = time
        _require(type(sample["observations"]) is list)
        seen = set()
        for obs in sample["observations"]:
            _check_observation(obs, dialogue, seen)
            observed = True
        if version == 2:
            _check_context(sample, dialogue, visit["source"] == "synthetic")
    _require(observed or allow_empty)


def _canonical(visit):
    _validate_record(visit)
    data = json.dumps(visit, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    _require(len(data) <= MAX_BYTES)
    return data


def encode_visit(job: tuple, source: str, duration_ms: int, samples: list) -> bytes:
    """Keep sample order, including ties. Numeric zero and unknown stay distinct."""
    try:
        _check_job(job, source)
        _require(type(samples) is list and samples and type(samples[0]) is dict)
        version = 2 if "quests" in samples[0] or "dialogue" in samples[0] else 1
        return _canonical(dict(zip(_JOB, job), version=version, source=source,
                               duration_ms=duration_ms, samples=samples))
    except (ValueError, OverflowError, RecursionError):
        raise ValueError(_INVALID) from None


def _decode(data):
    try:
        _require(type(data) is bytes and 0 < len(data) <= MAX_BYTES)
        visit = json.loads(data.decode("utf-8"))
        # Exact byte equality also rules out duplicate keys and hidden whitespace.
        _require(_canonical(visit) == data)
        return visit
    except (ValueError, OverflowError, RecursionError):
        raise ValueError(_INVALID) from None


def decode_visit(data: bytes) -> dict:
    """Validate an unbound local visit. Use validate_visit for a known assignment."""
    return _decode(data)


def validate_visit(data: bytes, job: tuple, source: str) -> dict:
    """Validate the whole file and bind it to the caller's expected job and source."""
    _check_job(job, source)
    visit = _decode(data)
    _require(tuple(visit[key] for key in _JOB) == job and visit["source"] == source)
    return visit


def save_visit(directory: Path, data: bytes, *, segmented=False) -> Path:
    """Publish a validated local visit once on a filesystem supporting hard links."""
    if segmented:
        from .segments import inspect_visit
        inspect_visit(data, directory, allow_partial=True)
    else:
        _decode(data)
    return store_object(directory, data, ".json")


def store_object(directory, data, suffix):
    """Content-addressed, atomic publication. Caller validates the payload first."""
    from .board import _check_path
    _require(suffix in (".gws", ".json"))
    try:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        _require(_check_path(directory, directory=True))
        target = directory / (hashlib.sha256(data).hexdigest() + suffix)
        temp = tempfile.NamedTemporaryFile(dir=directory, suffix=".part", delete=False)
        try:
            with temp:
                _require(temp.write(data) == len(data))
                temp.flush()
                os.fsync(temp.fileno())
            try:
                os.link(temp.name, target)
            except FileExistsError:
                # Another writer or an interrupted earlier attempt may have won.
                _require(_check_path(target))
                with target.open("rb") as existing:
                    _require(existing.read(len(data) + 1) == data)
        finally:
            Path(temp.name).unlink(missing_ok=True)
        return target
    except (OSError, ValueError, TypeError):
        raise ValueError("Visit storage failed") from None
