"""Measure the world-session pipeline at several sampling rates without a game.

Host read time is NOT measured here: it depends on Py4GW and must be measured
in game (the widget reports its slowest sample). This isolates GWWB's own
cost: scene validation and delta encoding on the host thread, and journal
writes with fsync on the worker.

Usage: python -B tools/py4gw/benchmark_world.py [--agents 20 60 150] [--rates 2 10 20] [--seconds 20]
Prints one JSON line per configuration.
"""
import argparse
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from WorldBuilder.gwwb_world.world_book import WorldBook  # noqa: E402
from WorldBuilder.gwwb_world.world_delta import SessionCodec  # noqa: E402
from WorldBuilder.gwwb_world.world_schema import KINDS, LIVING_PROFILE, LIVING_STATE  # noqa: E402
from WorldBuilder.gwwb_world.world_store import SessionJournal, canonical  # noqa: E402

CAPS = dict(compass=dict(radius=5000.0, status="declared"), events="off", kinds=sorted(KINDS), party_roles=False)


def _rows(agents, t):
    rows = []
    for n in range(agents):
        moving = n % 3 != 0
        state = dict.fromkeys(LIVING_STATE)
        state.update(x=float(n * 100 + (t * 0.3 if moving else 0)), y=float(n * 10), z=0.0, plane=0,
                     hp=1.0 - (t // 1000 % 10) / 20 if n % 5 == 0 else 1.0, max_hp=500, energy=0.5,
                     orientation=0.1 * n, vx=300.0 if moving else 0.0, vy=0.0, moving=moving,
                     dead=False, casting=False, attacking=n % 7 == 0 and t % 2000 < 1000)
        profile = dict.fromkeys(LIVING_PROFILE)
        profile.update(level=20, name_ref=1000 + n)
        rows.append(dict(native=n + 1, kind="enemy", model=50 + n % 4, signal=None, state=state,
                         read_profile=lambda p=profile: dict(p)))
    return rows


def _percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def run(agents, rate, seconds, folder, sync=True):
    interval = int(1000 / rate)
    book, codec = WorldBook(), SessionCodec()
    journal = SessionJournal(folder, "synthetic")
    journal.append([canonical(codec.open_span(0, 1, 0, interval, CAPS))], sync=sync)
    encode, write, size = [], [], 0
    for t in range(interval, seconds * 1000 + 1, interval):
        started = time.perf_counter_ns()
        tracks, _ = book.observe(t, _rows(agents, t))
        scene = dict(t_ms=t, instance_ms=t, tracks=tracks, events=[], interactions=[], quests=[],
                     risks=dict(array_full=False, competing_reader=False, possibly_full=False, unsupported=False))
        raw = canonical(codec.encode(scene))
        encode.append(time.perf_counter_ns() - started)
        started = time.perf_counter_ns()
        journal.append([raw], sync=sync)
        write.append(time.perf_counter_ns() - started)
        size += len(raw) + 1
    journal.discard()
    frames = len(encode)
    return dict(agents=agents, rate_hz=rate, interval_ms=interval, frames=frames, sync=sync,
                encode_ms_p50=round(statistics.median(encode) / 1e6, 3),
                encode_ms_p95=round(_percentile(encode, 0.95) / 1e6, 3),
                encode_ms_max=round(max(encode) / 1e6, 3),
                host_thread_share=round(statistics.mean(encode) / 1e6 / interval, 4),
                write_ms_p50=round(statistics.median(write) / 1e6, 3),
                write_ms_p95=round(_percentile(write, 0.95) / 1e6, 3),
                write_ms_max=round(max(write) / 1e6, 3),
                worker_share=round(statistics.mean(write) / 1e6 / interval, 4),
                bytes_per_minute=int(size / seconds * 60))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agents", type=int, nargs="+", default=[20, 60, 150])
    parser.add_argument("--rates", type=int, nargs="+", default=[2, 10, 20])
    parser.add_argument("--seconds", type=int, default=20)
    parser.add_argument("--no-sync", action="store_true")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as temp:
        for agents in args.agents:
            for rate in args.rates:
                print(json.dumps(run(agents, rate, args.seconds, Path(temp), sync=not args.no_sync)), flush=True)


if __name__ == "__main__":
    main()
