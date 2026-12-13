"""Synthetic GWWB script prototype. No game, host libraries or network required."""

import hashlib
import json
import math
import os
from pathlib import Path
import tempfile

FIXTURE = "SYN-PY4GW-01-v1"
MAX_BYTES = 1024 * 1024
DEFAULT_DIR = Path(__file__).resolve().parents[2] / ".local" / "gwwb"


def synthetic_events():
    """Only source in this prototype. Extra fields must never reach the file."""
    yield dict(kind="observation", t_ms=0, instance=1, native_id=42, generation=1,
               x=12.25, y=-8.5, z=0, plane=0, dialogue_ref=7, private="TEST_ONLY")
    yield dict(kind="gap", t_ms=100, until_ms=300)
    yield dict(kind="observation", t_ms=300, instance=2, native_id=42, generation=1,
               x=-3.75, y=8, z=None, plane=None, dialogue_ref=None)


def _uint(value, minimum=0):
    if type(value) is not int or not minimum <= value < 2**64:
        raise ValueError("Invalid synthetic integer")
    return value


def _coordinate(value):
    if type(value) not in (int, float) or not -(2**53) <= value <= 2**53 or not math.isfinite(value):
        raise ValueError("Invalid synthetic coordinate")
    return value


def _project(raw, seq):
    # Construct every field explicitly. Never serialize, log or merge the source object.
    time = _uint(raw["t_ms"])
    if raw["kind"] == "gap":
        return dict(kind="gap", seq=seq, t_ms=time, until_ms=_uint(raw["until_ms"], time + 1))
    if raw["kind"] != "observation":
        raise ValueError("Unknown synthetic event")
    return dict(
        kind="observation", seq=seq, t_ms=time,
        instance=_uint(raw["instance"], 1), native_id=_uint(raw["native_id"], 1),
        generation=_uint(raw["generation"], 1),
        x=_coordinate(raw["x"]), y=_coordinate(raw["y"]),
        z=None if raw["z"] is None else _coordinate(raw["z"]),
        plane=None if raw["plane"] is None else _uint(raw["plane"]),
        dialogue_ref=None if raw["dialogue_ref"] is None else _uint(raw["dialogue_ref"]),
    )


def _line(record):
    return (json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def _encode(fixture, events):
    # Validate in memory before creating any files.
    data = bytearray(_line(dict(kind="begin", version=1, fixture=fixture,
                                source="synthetic", coordinate_system="synthetic_xy",
                                unit="fixture_unit")))
    earliest = 0
    count = 0
    for count, raw in enumerate(events, 1):
        event = _project(raw, count)
        if event["t_ms"] < earliest:
            raise ValueError("Time regression or event inside a gap")
        earliest = event.get("until_ms", event["t_ms"])
        data.extend(_line(event))
        if len(data) > MAX_BYTES:
            raise ValueError("Synthetic session too large")
    if not count:
        raise ValueError("Empty fixture")
    data.extend(_line(dict(kind="end", records=count, sha256=hashlib.sha256(data).hexdigest())))
    if len(data) > MAX_BYTES:
        raise ValueError("Synthetic session too large")
    return bytes(data)


def encode_fixture():
    return _encode(FIXTURE, synthetic_events())


def _publish(directory, fixture, data):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / (fixture + ".jsonl")
    temp = tempfile.NamedTemporaryFile(dir=directory, suffix=".part", delete=False)
    try:
        with temp:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        # Publish without replacing a previous result, even if another run won the race.
        try:
            os.link(temp.name, target)
        except FileExistsError:
            if target.is_symlink() or not target.is_file() or target.stat().st_size != len(data):
                raise FileExistsError("Output conflict, original preserved") from None
            if target.read_bytes() != data:
                raise FileExistsError("Output conflict, original preserved") from None
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return target


def export(directory):
    return _publish(directory, FIXTURE, encode_fixture())


def export_simulation(directory, number, events):
    """Offline test doubles can supply other synthetic event sequences."""
    fixture = f"SYN-LOCAL-{_uint(number, 1)}"
    return _publish(directory, fixture, _encode(fixture, events))


_result = None


def main():
    """A repeating host callback must publish this synthetic session only once."""
    global _result
    if _result is None:
        _result = export(DEFAULT_DIR)
    return _result


if __name__ == "__main__":
    try:
        print(main())
    except (OSError, KeyError, ValueError):
        raise SystemExit("GWWB: export failed. Check the directory and preserve any existing file.") from None
