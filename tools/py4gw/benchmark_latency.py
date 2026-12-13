"""SYN-LATENCY-F-01. Inject one disk wait in the real journal, never in Py4GW."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, get_ident
from time import perf_counter, sleep, thread_time
from unittest.mock import patch

from rich_demo import plan
from WorldBuilder.gwwb_world.controller import Controller
from WorldBuilder.gwwb_world.profiles import require
from WorldBuilder.gwwb_world.rich_source import RichSynthetic
from WorldBuilder.gwwb_world.segments import canonical, inspect_visit


def compare(background, delay=9.805231):
    """Fixed 500 ms source times. Wall-paced after the first two samples."""
    require(0 < delay <= 12)
    job = (16, "enemy", 1, 1)
    actor = get_ident()
    started = Event()
    pending = False
    sync = os.fsync
    timings, ticks = {}, []
    now = 0

    def fsync(fd):
        if not started.is_set():
            started.set()
            t, cpu = perf_counter(), thread_time()
            sleep(delay)
            sync(fd)
            timings.update(wait_ms=round((perf_counter()-t)*1000, 3),
                           sync_cpu_ms=round((thread_time()-cpu)*1000, 3),
                           on_callback=get_ident() == actor)
        else:
            sync(fd)

    with TemporaryDirectory() as temp:
        base = Path(temp)
        plan(base, [job])
        c = Controller(RichSynthetic(), base / "private", base, "c"*32,
                       clock=lambda: now / 1000, background=background)
        def drain():
            while c.request:
                c.request[1].result(timeout=60)
                c.tick()

        try:
            drain()
            c.command("claim", job)
            drain()
            c.command("start", job)
            start = perf_counter()
            # Patch only the temporary experiment. The real sync is still executed.
            with patch("os.fsync", fsync):
                for i in range(22):
                    now = i * 500
                    remaining = start + i / 2 - perf_counter()
                    if remaining > 0:
                        sleep(remaining)
                    before = perf_counter()
                    c.tick()
                    ticks.append(perf_counter()-before)
                    require(c.active == job and not c.error)
                    if i == 0:
                        require(started.wait(timeout=5))
                        pending = c.state()["unsynced"] > 0
                c.command("stop")
                drain()
            require(c.jobs[job] == "submitted")
            path, = (base / "synthetic").glob("*.json")
            data = inspect_visit(path.read_bytes(), path.parent, collect=True)
            source = RichSynthetic()
            expected = [source.capture("enemy", n * 500) for n in range(22)]
            require(canonical(expected) == canonical(data["rich"]))
            return dict(background=background, samples=len(expected), identical=True,
                        sha256=sha256(canonical(data["rich"])).hexdigest(),
                        max_callback_ms=round(1000 * max(ticks), 3),
                        over_period=sum(t > 0.500 for t in ticks),
                        pending_visible=pending, writer=c.last_write, **timings)
        finally:
            c.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--delay", type=float, default=9.805231, help="Seconds inserted before one fsync")
    seconds = parser.parse_args().delay
    for mode in (False, True):
        print(json.dumps(compare(mode, seconds)), flush=True)
