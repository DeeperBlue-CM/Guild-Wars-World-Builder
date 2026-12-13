"""SYN-SESSION-01-v1. Accelerated synthetic clock, real Controller and local disk."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

from benchmark_journal import JOB, SOURCE, sample
import visit_backup
from WorldBuilder.gwwb_world.controller import Controller
from WorldBuilder.gwwb_world.provider import Synthetic
from WorldBuilder.gwwb_world.visit import MAX_BYTES
from WorldBuilder.gwwb_world.segments import inspect_visit

HOUR_MS = 3_600_000
PERIOD_MS = 500


class Fixture(Synthetic):
    def __init__(self, entities):
        super().__init__()
        self.entities = entities
        self.ms = 0

    def sample(self, category):
        return sample(self.ms)["observations"][:self.entities]


def check(condition):
    if not condition:
        raise ValueError("Unexpected session result")


def settle(controller):
    controller.request[1].result(timeout=240)
    controller.tick()


def measure(entities, dense, reader=None):
    with TemporaryDirectory() as temp:
        root = Path(temp) / "plan"
        root.mkdir()
        local = root / "local"
        fixture = Fixture(entities)
        plan = dict(version=1, jobs=[dict(zip(("map_id", "category", "context", "slot"), JOB))])
        (root / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        controller = Controller(fixture, local, root, "a" * 32, clock=lambda: fixture.ms / 1000)
        try:
            settle(controller)
            controller.command("claim", JOB)
            settle(controller)
            start = perf_counter()
            controller.command("start", JOB)
            check(controller.active == JOB)
            peak = 0
            for ms in range(0, HOUR_MS, PERIOD_MS):
                fixture.ms = ms
                before = perf_counter()
                controller.tick()
                peak = max(peak, perf_counter() - before)
                check(controller.active == JOB and not controller.error)
            fixture.ms = HOUR_MS
            controller.command("stop")
            settle(controller)
            elapsed = perf_counter() - start
            check(controller.pending is None and controller.request is None and controller.active is None)
            check(controller.jobs[JOB] == "submitted")
        finally:
            controller.close()

        output, = local.rglob("*.json")
        check(output.parent == local / "archive")
        raw = output.read_bytes()
        check(len(raw) <= MAX_BYTES and output.stem == sha256(raw).hexdigest())
        check(not list(local.rglob("*.jsonl")))
        deposits = list((root / SOURCE).glob("*.json"))
        check(len(deposits) == 1 and deposits[0].read_bytes() == raw)
        backup, restored = Path(temp) / "copy", Path(temp) / "restored"
        digest = visit_backup.create(root, backup)
        check(visit_backup.verify(backup, digest) == 1)
        check(visit_backup.restore(backup, restored, digest) == 1)
        restored_visit = restored / SOURCE / deposits[0].name
        check(restored_visit.read_bytes() == raw)
        if reader:
            subprocess.run([reader, "visit", str(restored_visit)], check=True,
                           stdout=subprocess.DEVNULL)
        record = inspect_visit(raw, restored_visit.parent, JOB, SOURCE, collect=True)
        check((record["version"] == 3) == dense)
        sizes = [len(raw)]
        for key in record.get("segments", []):
            name = key + ".gws"
            blob = (output.parent / name).read_bytes()
            check(blob == (root / SOURCE / name).read_bytes() == (restored / SOURCE / name).read_bytes())
            sizes.append(len(blob))
        check(max(sizes) <= MAX_BYTES)
        frames = record["samples"]
        check(len(frames) * PERIOD_MS == fixture.ms and record["duration_ms"] == fixture.ms - PERIOD_MS)
        for i, frame in enumerate(frames):
            expected = sample(i * PERIOD_MS)
            expected["observations"] = expected["observations"][:entities]
            check(frame == expected)
        return dict(entities=entities, samples=len(frames), observations=len(frames) * entities,
                    last_sample_ms=record["duration_ms"], stop_ms=fixture.ms,
                    bytes=sum(sizes), limit=MAX_BYTES, sha256=output.stem, storage=output.parent.name,
                    segments=len(sizes) - 1, largest=max(sizes), max_tick_ms=round(peak * 1000, 3),
                    deposits=len(deposits), identical=True, restored=True, rust_checked=bool(reader),
                    elapsed_s=round(elapsed, 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reader", type=Path, help="Local gwwb-kit executable for restored visits")
    args = parser.parse_args()
    print("SYN-SESSION-01-v1 | 2 Hz | simulated clock, no pacing or UI", flush=True)
    try:
        print(json.dumps(measure(10, False, args.reader)), flush=True)
        print(json.dumps(measure(100, True, args.reader)), flush=True)
    except OSError:
        raise SystemExit("Local storage failure during synthetic session") from None
