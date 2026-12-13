"""SYN-DELTA-E-01. Compare full frames to the restored, streaming visit."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter, thread_time

from benchmark_enriched import measure
from rich_demo import plan
import visit_backup
from WorldBuilder.gwwb_world.controller import Controller
from WorldBuilder.gwwb_world.profiles import require
from WorldBuilder.gwwb_world.provider import Synthetic
from WorldBuilder.gwwb_world.segments import canonical, inspect_visit


class Feed(Synthetic):
    frame = None

    def capture(self, category, t_ms):
        require(t_ms == self.frame["t_ms"])
        return self.frame


def run(ticks, agents, reader=None, *, background=True):
    feed = Feed()
    incoming, outgoing = sha256(), sha256()
    full_bytes = peak = replayed = actions = 0
    timings = []
    worst = None
    now = 0
    job = (16, "enemy", 1, 1)
    start = perf_counter()
    with TemporaryDirectory() as temp:
        base = Path(temp)
        team = base / "team"
        team.mkdir()
        plan(team, [job])
        c = Controller(feed, base / "private", team, "b" * 32, clock=lambda: now / 1000,
                       background=background)

        def settle():
            while c.request:
                c.request[1].result(timeout=480)
                c.tick()
                require(not c.error)

        def store(frame):
            nonlocal now, full_bytes, peak, worst
            now = frame["t_ms"]
            raw = canonical(frame) + b"\n"
            full_bytes += len(raw)
            incoming.update(raw)
            feed.frame = frame
            if c.writer:
                c.writer.checkpoint()  # No pacing in this benchmark. Outside the callback.
            before, cpu = perf_counter(), thread_time()
            c.tick()
            timings.append(perf_counter() - before)
            if timings[-1] > peak:
                worst = dict(t_ms=now, cpu_ms=round((thread_time() - cpu) * 1000, 3),
                             pending=c.writer.poll() if c.writer else 0)
            peak = max(peak, timings[-1])
            require(c.active == job and not c.error)

        def replay(frame):
            nonlocal replayed, actions
            replayed += len(frame["entities"])
            actions += len(frame["window"]["events"])
            outgoing.update(canonical(frame) + b"\n")

        try:
            settle()
            c.command("claim", job)
            settle()
            c.command("start", job)
            evidence, _ = measure(ticks, agents, on_frame=store)
            require(c.frames == ticks)
            c.command("stop")
            settle()
            require(c.jobs[job] == "submitted")
        finally:
            c.close()
        saved = perf_counter() - start
        backup, restored = base / "copy", base / "restored"
        digest = visit_backup.create(team, backup)
        require(visit_backup.restore(backup, restored, digest) == 1)
        path, = (restored / "synthetic").glob("*.json")
        raw = path.read_bytes()
        record = inspect_visit(raw, path.parent, job, "synthetic", on_rich=replay)
        require(record["version"] == 4 and record["status"] == "complete")
        require(incoming.digest() == outgoing.digest() and replayed == ticks * agents)
        require(actions == evidence["events"]["rows"])
        if reader:
            subprocess.run([reader, "visit", str(path)], check=True, stdout=subprocess.DEVNULL)
        sizes = [(path.parent / (key + ".gws")).stat().st_size for key in record["segments"]]
        stored = len(raw) + sum(sizes)
        return dict(samples=ticks, observations=replayed, actions=actions, writer=c.last_write,
                    interactions=evidence["interactions"]["rows"], frame_sha256=incoming.hexdigest(),
                    identical=True, restored=True, rust_checked=bool(reader), segments=len(sizes),
                    largest=max(sizes), bytes=stored, full_bytes=full_bytes,
                    saved_percent=round(100 * (1 - stored / full_bytes), 2),
                    p99_tick_ms=round(sorted(timings)[(ticks * 99 - 1) // 100] * 1000, 3),
                    over_period=sum(t > 0.500 for t in timings),
                    max_tick_ms=round(1000 * peak, 3), worst_tick=worst, timing=c.slowest_sample,
                    through_deposit_s=round(saved, 3),
                    total_s=round(perf_counter() - start, 3))


if __name__ == "__main__":
    args = ArgumentParser()
    args.add_argument("--ticks", type=int, default=7200)
    args.add_argument("--agents", type=int, default=100)
    args.add_argument("--reader", type=Path)
    args.add_argument("--sync", action="store_true", help="Compare the previous inline journal")
    options = args.parse_args()
    print(json.dumps(run(options.ticks, options.agents, options.reader, background=not options.sync)))
