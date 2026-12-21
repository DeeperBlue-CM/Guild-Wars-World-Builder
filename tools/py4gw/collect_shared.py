"""Collect tester recordings from a synced shared folder (ADR 0006). Prints counts only.

Usage:
  python -B tools/py4gw/collect_shared.py --from SHARED_ROOT [--home DIR]

SHARED_ROOT is the owner's local copy of the shared folders, for example the
Google Drive folder that holds one subfolder per tester. Every
`gwwb-share-v1/<contributor>/` folder found up to four levels below it is read
as untrusted input:

- only content-hash names in `sessions/`, `maps/` and `clock/` are considered,
  size-limited, never through a link;
- each candidate is copied to a local staging folder and validated there with
  the GWWB readers: hash, seal and segments for a session, format for a decor
  or clock file, which must also name an accepted session of that contributor;
- accepted files go to <home>/contributions/<contributor>/py4gw-reforged/
  {saved,partial,maps,clock}, read-only. An identical file is skipped. A
  different file under an existing name is a conflict and is never replaced.

Nothing is ever written, moved or deleted in the shared folder. The output
holds counts only: no path, session id, contributor id or model id.
"""
import argparse
from collections import Counter
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from WorldBuilder.gwwb_world import world_clock, world_progress, world_props  # noqa: E402
from WorldBuilder.gwwb_world.world_share import LAYOUT, SOURCE  # noqa: E402
from WorldBuilder.gwwb_world.world_store import MAX_BYTES, load_session  # noqa: E402

DEPTH = 4
CONTRIBUTOR = re.compile(r"^[0-9a-f]{16}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
LIMITS = {"sessions": MAX_BYTES, "maps": world_props.MAX_BYTES, "clock": world_clock.MAX_BYTES,
          "progress": world_progress.MAX_BYTES}
SUFFIXES = {"sessions": (".json", ".gws"), "maps": (".json",), "clock": (".json",), "progress": (".json",)}


def _linked(path):
    """A symbolic link or a Windows junction. Cloud placeholders are not links."""
    is_junction = getattr(path, "is_junction", None)
    return path.is_symlink() or (is_junction is not None and is_junction())


def _plain_dir(path):
    try:
        return path.is_dir() and not _linked(path)
    except OSError:
        return False


def find_layouts(root, depth=DEPTH):
    """Every <LAYOUT> folder at most `depth` levels below root, links never followed."""
    found, frontier = [], [Path(root)]
    for _ in range(depth + 1):
        following = []
        for folder in frontier:
            if not _plain_dir(folder):
                continue
            if folder.name == LAYOUT:
                found.append(folder)
                continue
            try:
                following += sorted(child for child in folder.iterdir() if _plain_dir(child))
            except OSError:
                continue
        frontier = following
    return found


def _stage(source, target, limit):
    """Copy at most `limit` bytes of a regular file. Returns False when it is not one, or too large."""
    try:
        info = source.lstat()
        if _linked(source) or not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            return False
        with source.open("rb") as stream:
            data = stream.read(limit + 1)
    except OSError:
        return False
    if len(data) > limit:
        return False
    target.write_bytes(data)
    return True


def _publish(source, target, counts, key):
    """Copy a validated staged file into the collection, read-only. Never replaces a different file."""
    data = source.read_bytes()
    if target.exists():
        counts[f"{key}_conflict" if target.read_bytes() != data else f"{key}_known"] += 1
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.part")
    tmp.write_bytes(data)
    os.replace(tmp, target)
    target.chmod(stat.S_IREAD)
    counts[f"{key}_new"] += 1


def collect_contributor(folder, collection, staging, counts):
    """Validate one contributor folder in `staging`, then publish into `collection`."""
    for sub in ("sessions", "maps", "clock", "progress"):
        (staging / sub).mkdir(parents=True)
        source = folder / sub
        if not _plain_dir(source):
            continue
        try:
            entries = sorted(source.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.suffix not in SUFFIXES[sub] or not HEX64.match(entry.stem):
                counts["ignored"] += 1
                continue
            if not _stage(entry, staging / sub / entry.name, LIMITS[sub]):
                counts["rejected"] += 1
    accepted, used = {}, set()
    for manifest in sorted((staging / "sessions").glob("*.json")):
        try:
            record, _ = load_session(manifest, allow_partial=True)
            if record.get("source") != SOURCE or record.get("status") not in ("complete", "partial"):
                raise ValueError("Unexpected session")
        except Exception:  # Untrusted input: any failure means invalid.
            counts["session_invalid"] += 1
            continue
        status = "saved" if record["status"] == "complete" else "partial"
        accepted[record["session"]] = (manifest, status, record["segments"])
        used.add(manifest.name)
        used.update(f"{s}.gws" for s in record["segments"])
    counts["segment_unused"] += sum(1 for p in (staging / "sessions").glob("*.gws") if p.name not in used)
    target = collection / SOURCE
    for manifest, status, segments in accepted.values():
        for segment in segments:
            _publish(staging / "sessions" / f"{segment}.gws", target / status / f"{segment}.gws", counts, "segment")
        _publish(manifest, target / status / manifest.name, counts, "session")
    for sub, loader in (("maps", world_props.load), ("clock", world_clock.load), ("progress", world_progress.load)):
        for path in sorted((staging / sub).glob("*.json")):
            try:
                body = loader(path)
            except Exception:  # Untrusted input: any failure means invalid.
                counts[f"{sub}_invalid"] += 1
                continue
            if body.get("session") not in accepted or body.get("source") != SOURCE:
                counts[f"{sub}_orphan"] += 1
                continue
            _publish(path, target / sub / path.name, counts, sub)


def collect(shared_root, home):
    counts = Counter()
    contributions = Path(home) / "contributions"
    contributions.mkdir(parents=True, exist_ok=True)
    contributors = set()
    for layout in find_layouts(shared_root):
        try:
            children = sorted(layout.iterdir())
        except OSError:
            continue
        for folder in children:
            if not _plain_dir(folder) or not CONTRIBUTOR.match(folder.name):
                counts["ignored"] += 1
                continue
            contributors.add(folder.name)
            with tempfile.TemporaryDirectory(dir=contributions, prefix=".staging-") as staging:
                collect_contributor(folder, contributions / folder.name, Path(staging), counts)
    counts["contributors"] = len(contributors)
    return counts


def lines(counts):
    c = counts
    return [
        f"Contributors {c['contributors']}.",
        f"Recordings new {c['session_new']}, already collected {c['session_known']}, "
        f"invalid {c['session_invalid']}, conflicts {c['session_conflict']}.",
        f"Segments new {c['segment_new']}, already collected {c['segment_known']}, unused {c['segment_unused']}.",
        f"Decor snapshots new {c['maps_new']}, already collected {c['maps_known']}, "
        f"invalid {c['maps_invalid']}, without an accepted recording {c['maps_orphan']}.",
        f"Span clocks new {c['clock_new']}, already collected {c['clock_known']}, "
        f"invalid {c['clock_invalid']}, without an accepted recording {c['clock_orphan']}.",
        f"Quest and progress records new {c['progress_new']}, already collected {c['progress_known']}, "
        f"invalid {c['progress_invalid']}, without an accepted recording {c['progress_orphan']}.",
        f"Files ignored {c['ignored']}, refused (not a regular file or too large) {c['rejected']}, "
        f"other conflicts {c['segment_conflict'] + c['maps_conflict'] + c['clock_conflict'] + c['progress_conflict']}.",
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Collect tester recordings from a synced shared folder.")
    parser.add_argument("--from", dest="shared", required=True, help="local copy of the shared folders")
    parser.add_argument("--home", help="GWWB home (default: %%LOCALAPPDATA%%/GWWB)")
    args = parser.parse_args(argv)
    home = Path(args.home) if args.home else Path(os.environ.get("LOCALAPPDATA", ".")) / "GWWB"
    shared = Path(args.shared)
    if not _plain_dir(shared):
        print("The shared folder was not found.")
        return 2
    try:
        if shared.resolve() == home.resolve() or home.resolve() in shared.resolve().parents:
            print("Choose the shared folder, not the GWWB data folder.")
            return 2
    except OSError:
        print("The shared folder was not found.")
        return 2
    for line in lines(collect(shared, home)):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
