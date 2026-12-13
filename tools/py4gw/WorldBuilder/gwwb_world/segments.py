"""Version 3. Publish immutable segments before the final manifest.

The seal detects accidental edits only. It never authenticates the producer.
Single-file v1/v2 input remains readable. No host dependency.
"""
from hashlib import sha256
import json
from pathlib import Path
import re

from .visit import (MAX_BYTES, _JOB, _check_fields, _check_job, _require,
                    _uint, _validate_record, decode_visit, store_object)


def canonical(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _hex(value, size):
    return type(value) is str and len(value) == size and re.fullmatch("[0-9a-f]+", value)


def _identity(job, source, session, version=3):
    _check_job(job, source)
    _require(_hex(session, 32))
    _require(type(version) is int and version in (3, 4))
    _require(version == 3 or job[1] in ("npc", "enemy"))
    return dict(zip(_JOB, job), version=version, source=source, session=session)


def _check_samples(samples, job, source, previous):
    _require(type(samples) is list and samples and type(samples[-1]) is dict)
    duration = samples[-1].get("t_ms")
    _validate_record(dict(zip(_JOB, job), version=2, source=source,
                          duration_ms=duration, samples=samples), allow_empty=True)
    _require(samples[0]["t_ms"] >= previous)
    return duration


def write_segment(directory, job, source, session, index, samples):
    header = _identity(job, source, session)
    _require(_uint(index))
    _check_samples(samples, job, source, 0)
    data = canonical(dict(header, index=index, samples=samples))
    _require(len(data) <= MAX_BYTES)
    return store_object(directory, data, ".gws").stem


def manifest(job, source, session, duration, digests, status, version=3):
    header = _identity(job, source, session, version)
    _require(_uint(duration) and status in ("complete", "partial"))
    _require(type(digests) is list and digests and all(_hex(h, 64) for h in digests))
    _require(len(set(digests)) == len(digests))
    record = dict(header, duration_ms=duration, segments=digests, status=status)
    data = canonical(dict(record, seal=sha256(canonical(record)).hexdigest()))
    _require(len(data) <= MAX_BYTES)
    return data


def read_segment(directory, digest, job, source, session, index, previous, decoder=None,
                 on_frame=None):
    from .board import _check_path, _read
    _require(_hex(digest, 64) and _check_path(Path(directory), directory=True))
    data = _read(Path(directory) / (digest + ".gws"), MAX_BYTES)
    _require(data and sha256(data).hexdigest() == digest)
    try:
        record = json.loads(data.decode("utf-8"))
        _require(type(record) is dict)
        samples = record.get("samples")
        expected = dict(_identity(job, source, session, 4 if decoder else 3), index=index, samples=samples)
        _require(data == canonical(expected))
        if decoder is None:
            duration = _check_samples(samples, job, source, previous)
        else:
            _require(type(samples) is list and samples)
            for row in samples:
                frame = decoder.decode(row)
                if on_frame:
                    on_frame(frame, decoder.quests)
            duration = decoder.last
        return data, samples, duration
    except (ValueError, RecursionError, OverflowError, TypeError):
        raise ValueError("Invalid visit segment") from None


def inspect_visit(data, directory, job=None, source=None, *, collect=False,
                  allow_partial=False, on_segment=None, on_rich=None):
    """Check all segments in order. Never use a supplied file path from a manifest.

    on_segment may only stage verified content-addressed objects. The caller
    publishes the manifest after the whole sequence passes.
    """
    _require(type(data) is bytes and 0 < len(data) <= MAX_BYTES)
    try:
        record = json.loads(data.decode("utf-8"))
        _require(type(record) is dict)
        actual = tuple(record.get(k) for k in _JOB)
        origin = record.get("source")
        if job is not None:
            _check_job(job, source)
            _require(actual == job)
        if source is not None:
            _require(origin == source)
        version = record.get("version")
        if version not in (3, 4):
            return decode_visit(data)
        _check_fields(record, {*_JOB, "version", "source", "session", "duration_ms",
                               "status", "seal", "segments"})
        session, digests = record["session"], record["segments"]
        _require(record["status"] == "complete" or allow_partial)
        _require(manifest(actual, origin, session, record["duration_ms"], digests,
                          record["status"], version) == data)
        previous, observed = 0, False
        decoder = None
        if version == 4:
            from .delta import Delta, positions
            decoder = Delta(origin)
            if collect:
                record["rich"] = []

        def replay(frame, quests):
            if collect:
                record["rich"].append(frame)
                record["samples"].append(positions(frame, quests))
            if on_rich:
                on_rich(frame)

        if collect:
            record["samples"] = []
        for i, digest in enumerate(digests):
            raw, samples, previous = read_segment(directory, digest, actual, origin, session, i,
                                                  previous, decoder, replay if collect or on_rich else None)
            observed |= bool(decoder.highest) if decoder else any(s["observations"] for s in samples)
            if collect and not decoder:
                record["samples"].extend(samples)
            if on_segment:
                on_segment(digest + ".gws", raw)
        _require(previous == record["duration_ms"] and observed)
        return record
    except (ValueError, TypeError, RecursionError, OverflowError, KeyError):
        raise ValueError("Invalid visit or incomplete session") from None


def transfer(data, origin, destination, job, source):
    """Stage objects under the board job lock using its publication primitive."""
    from .board import _publish, _read

    def stage(name, raw):
        path = destination / name
        existing = _read(path, MAX_BYTES)
        if existing is None:
            _publish(path, raw)
        else:
            _require(existing == raw)

    return inspect_visit(data, origin, job, source, on_segment=stage)


def stage_local(data, origin, destination, job, source, status):
    """Relocate previously validated bytes within the locked local queue only.

    The producer validated each sample before journaling. Restored manifests
    pass inspect_visit on open. Recheck every digest without deserializing all
    observations on the UI thread. The independent board reader validates again.
    """
    from .board import _check_path, _read
    record = json.loads(data)
    if record.get("version") not in (3, 4):
        return []
    ids = record["segments"]
    _require(data == manifest(job, source, record["session"], record["duration_ms"], ids, status,
                              record["version"]))
    _require(_check_path(origin, directory=True))
    for digest in ids:
        raw = _read(origin / (digest + ".gws"), MAX_BYTES)
        _require(raw and sha256(raw).hexdigest() == digest)
        store_object(destination, raw, ".gws")
    return ids
