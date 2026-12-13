"""SYN-JOURNAL-01-v1. One synthetic minute per rate, no pacing or host calls."""

from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from WorldBuilder.gwwb_world.board import _locked
from WorldBuilder.gwwb_world.recovery import Journal, recover
from WorldBuilder.gwwb_world.segments import inspect_visit
from WorldBuilder.gwwb_world.visit import MAX_BYTES, encode_visit

JOB = (12, "npc", 1, 1)
SOURCE = "synthetic"
ENTITIES = 100


def sample(t_ms):
    observations = [
        dict(local_id=i, model_id=1 + i % 7, x=i + t_ms / 1000, y=-i * 3,
             z=None if i % 5 == 0 else 0, plane=0, dialogue_ref=None)
        for i in range(1, ENTITIES + 1)
    ]
    return dict(t_ms=t_ms, observations=observations, quests=None, dialogue=None)


def measure(hz):
    period_ms = 1000 // hz
    frames = [sample(t) for t in range(0, 60_000, period_ms)]
    expected = encode_visit(JOB, SOURCE, frames[-1]["t_ms"], frames)
    if len(expected) + 512 > MAX_BYTES:
        raise ValueError("Synthetic sequence exceeds the visit budget")
    digest = sha256(expected).hexdigest()
    durations = []
    with TemporaryDirectory() as temp:
        root = Path(temp)
        lock = root / "session.lock"
        with _locked(lock):
            journal = Journal(root, JOB, SOURCE)
            previous = 0
            try:
                for frame in frames:
                    # Time only validation, serialization, hashing and durable append.
                    start = perf_counter_ns()
                    journal.append(frame, previous)
                    durations.append(perf_counter_ns() - start)
                    previous = frame["t_ms"]
            finally:
                journal.close()
            journal_bytes = journal.path.stat().st_size
        with _locked(lock):
            if recover(root, SOURCE) != (1, 0) or recover(root, SOURCE) != (0, 0):
                raise ValueError("Expected exactly one successful recovery")
            partial, = (root / "partial").glob("*.json")
            record = inspect_visit(partial.read_bytes(), partial.parent, JOB, SOURCE,
                                   collect=True, allow_partial=True)
            if record["status"] != "partial" or encode_visit(JOB, SOURCE, record["duration_ms"], record["samples"]) != expected:
                raise ValueError("Recovered bytes differ from the expected visit")
            segment, = (root / "partial").glob("*.gws")
            if {p for p in root.rglob("*") if p.is_file()} != {lock, partial, segment}:
                raise ValueError("Unexpected output outside partial recovery")

    durations.sort()

    def percentile(p):
        return round(durations[ceil(len(durations) * p / 100) - 1] / 1_000_000, 3)

    return dict(hz=hz, period_ms=period_ms, samples=len(frames), entities=ENTITIES,
                p50_ms=percentile(50), p95_ms=percentile(95), max_ms=percentile(100),
                over_period=sum(ns > period_ms * 1_000_000 for ns in durations),
                journal_bytes=journal_bytes, v2_equivalent_bytes=len(expected),
                v2_equivalent_sha256=digest, identical=True, submissions=0)


if __name__ == "__main__":
    print("SYN-JOURNAL-01-v1 | 60 simulated seconds, no pacing | Journal.append incl. fsync | nearest rank")
    try:
        for rate in (2, 10, 20):
            print(json.dumps(measure(rate)), flush=True)
    except OSError:
        raise SystemExit("Local storage failure during synthetic journal benchmark") from None
