"""Build a D1 session dataset: world sessions in, dataset folder out. Offline and deterministic.

Usage:
  python -B tools/dataset/build.py SESSION [SESSION ...] [--out DIR] [--route FILE ...] [--salt TEXT]
                                   [--allow-partial]
  python -B tools/dataset/build.py --syn-run-01 [--out DIR]

SESSION is a manifest (<sha256>.json) or a session folder; for a folder every
saved/*.json below it is read (and partial/*.json with --allow-partial). Any
invalid session, such as one with a missing segment, stops the build and
nothing is written. The output defaults to .local/dataset (gitignored).
--syn-run-01 first records the fictional SYN-RUN-01 sessions into a temporary
folder (this step uses the recorder), then builds from them.
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from gwwb_dataset import DatasetError  # noqa: E402
from gwwb_dataset.export import build  # noqa: E402


def _inputs(items, allow_partial):
    paths = []
    for item in items:
        path = Path(item)
        if path.is_dir():
            found = sorted(path.rglob("saved/*.json"))
            if allow_partial:
                found += sorted(path.rglob("partial/*.json"))
            if not found:
                raise DatasetError("A session folder holds no manifest")
            paths += found
        else:
            paths.append(path)
    return paths


def _routes(files):
    routes = []
    for file in files or ():
        try:
            routes.append(json.loads(Path(file).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            raise DatasetError("Unreadable route definition") from None
    return routes or None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sessions", nargs="*")
    parser.add_argument("--out", default=str(ROOT / ".local" / "dataset"))
    parser.add_argument("--route", action="append", help="Route definition JSON (default: SYN-ROUTE-01)")
    parser.add_argument("--salt", default=None, help="Salt for run keys and split buckets")
    parser.add_argument("--allow-partial", action="store_true")
    parser.add_argument("--syn-run-01", action="store_true", help="Record and build the SYN-RUN-01 fixture")
    args = parser.parse_args(argv)
    if bool(args.sessions) == args.syn_run_01:
        parser.error("give session paths or --syn-run-01")
    options = dict(routes=_routes(args.route), allow_partial=args.allow_partial)
    if args.salt is not None:
        options["salt"] = args.salt
    try:
        if args.syn_run_01:
            import syn_run_01
            with tempfile.TemporaryDirectory() as home:
                path, manifest = build(syn_run_01.generate(Path(home)), Path(args.out), **options)
        else:
            path, manifest = build(_inputs(args.sessions, args.allow_partial), Path(args.out), **options)
    except DatasetError as error:
        print(f"Build failed: {error}", file=sys.stderr)
        return 1
    print(path)
    print(json.dumps(manifest["counts"], sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
