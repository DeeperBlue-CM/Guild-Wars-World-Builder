"""Record the SYN-WORLD-01 synthetic world session without a game.

Usage: python -B tools/py4gw/world_demo.py [output-home] [--until MS] [--interval MS]
Prints the manifest path. Output defaults to .local/world-demo under the repository.
"""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from WorldBuilder.gwwb_world.world_recorder import WorldRecorder  # noqa: E402
from WorldBuilder.gwwb_world.world_synthetic import SyntheticWorld  # noqa: E402


class _Clock:
    def __init__(self):
        self.ms = 0

    def seconds(self):
        return self.ms / 1000

    def elapsed(self):
        return self.ms


def record(home, until=5000, interval=500, gaps=(), failures=()):
    clock = _Clock()
    world = SyntheticWorld(clock.elapsed)
    world.failures = set(failures)
    recorder = WorldRecorder(world, home, clock=clock.seconds, interval_ms=interval)
    try:
        recorder.start()
        t = 0
        while t < until:
            t += interval
            if t in gaps:
                continue
            clock.ms = t
            recorder.tick()
        recorder.stop()
        while recorder.saving is not None:
            recorder.saving.result(timeout=30)
            recorder.tick()
        if recorder.last_saved is None:
            raise SystemExit("Nothing recorded")
        return recorder.last_saved["path"]
    finally:
        recorder.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("home", nargs="?", default=str(Path(__file__).resolve().parents[2] / ".local" / "world-demo"))
    parser.add_argument("--until", type=int, default=5000)
    parser.add_argument("--interval", type=int, default=500)
    args = parser.parse_args(argv)
    print(record(Path(args.home), args.until, args.interval))


if __name__ == "__main__":
    main()
