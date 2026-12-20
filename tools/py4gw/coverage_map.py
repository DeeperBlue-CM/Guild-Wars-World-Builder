"""Build a coverage summary and an offline coverage map from local world sessions.

Usage:
  python -B tools/py4gw/coverage_map.py [INPUT ...] [--baseline SUMMARY] [--pathing PATHING]
                                        [--context-file VARIANTS] [--withdraw DIGEST ...]
                                        [--allow-partial] [--summary OUT.json] [--html OUT.html]

INPUT is a gwwb-session manifest (saved/<sha256>.json, its segments beside it)
or a gwwb-coverage summary. Inputs are merged offline; the same session given
twice counts once. --baseline sets the snapshot that "new contribution" is
measured against. --pathing is a private local gwwb-pathing JSON (never commit
game-derived pathing). --context-file is a local gwwb-map-variants JSON that
labels event variants of maps (for example a seasonal town) and their regular
maps; labels never merge scopes. Nothing is uploaded. The HTML map is private
by default. Exit status: 0 on success, 2 when an input cannot be read
(constant message). The build and the page live in gwwb_world.world_coverage.
"""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from WorldBuilder.gwwb_world import exploration  # noqa: E402
from WorldBuilder.gwwb_world.world_coverage import (  # noqa: E402,F401
    ERRORS, MAX_INPUT, PAGE, PATHING_FORMAT, _kind, _publish, _read, build, build_local_map,
    context_from_variants, read_context, read_inputs, read_pathing, render)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    root = Path(__file__).resolve().parents[2] / ".local" / "coverage"
    parser.add_argument("inputs", nargs="*")
    parser.add_argument("--baseline")
    parser.add_argument("--pathing")
    parser.add_argument("--context-file")
    parser.add_argument("--withdraw", action="append", default=[])
    parser.add_argument("--allow-partial", action="store_true")
    parser.add_argument("--summary", default=str(root / "coverage-summary.json"))
    parser.add_argument("--html", default=str(root / "coverage-map.html"))
    args = parser.parse_args(argv)
    try:
        try:
            context_of = read_context(args.context_file) if args.context_file else None
        except (OSError, ValueError, KeyError, TypeError, UnicodeDecodeError, RecursionError):
            raise ValueError("context") from None
        summary, report = build(args.inputs, baseline=args.baseline, pathing=args.pathing,
                                withdraw=args.withdraw, allow_partial=args.allow_partial,
                                context_of=context_of)
    except ValueError as error:
        key = str(error) if str(error) in ERRORS else "input"
        _publish(args.html, render(dict(state="error", error=key, message=ERRORS[key], scopes=[])))
        print(ERRORS[key], file=sys.stderr)
        return 2
    _publish(args.summary, exploration.summary_bytes(summary))
    _publish(args.html, render(report))
    print(args.summary)
    print(args.html)
    return 0


if __name__ == "__main__":
    sys.exit(main())
