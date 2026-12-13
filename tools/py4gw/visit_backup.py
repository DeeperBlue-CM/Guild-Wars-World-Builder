"""Offline synthetic board snapshots. No widget, network, extraction or live board writes."""

import argparse
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
import ntpath
from pathlib import Path
import re
import sys

from WorldBuilder.gwwb_world.board import _check_job, _check_path, _plan, _publish, _read
from WorldBuilder.gwwb_world.segments import inspect_visit
from WorldBuilder.gwwb_world.visit import MAX_BYTES

SOURCE = "synthetic"
KEYS = ("map_id", "category", "context", "slot")
MANIFEST_LIMIT = 4 * 1024 * 1024


def _require(condition):
    if not condition:
        raise ValueError("Invalid snapshot or destination")


def _safe_name(name):
    # Refuse alternate data streams, Win32 normalization and DOS devices even
    # when preparing a snapshot from another OS.
    _require(name and not name.endswith((" ", ".")) and not re.search(r'[\x00-\x1f<>:"/\\|?*]', name))
    if hasattr(ntpath, "isreserved"):
        _require(not ntpath.isreserved(name))
    else:
        _require(not re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]",
                                  name.partition(".")[0].rstrip().upper()))


def _directory(path):
    path = Path(path).absolute()
    _require(not path.anchor.startswith(("\\\\", "//")))
    for name in path.parts[1:]:
        _safe_name(name)
    for ancestor in reversed(path.parents):
        _require(_check_path(ancestor, directory=True))
    _require(_check_path(path, directory=True))
    return path.resolve(strict=True)


def _json(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _plan_bytes(entries):
    data = _json(dict(version=1, jobs=[dict(zip(KEYS, job)) for job in entries]))
    _require(len(data) <= 1024 * 1024)
    return data


def _manifest(entries):
    # Preserve plan order, including jobs without a submission. No supplied file names.
    return _json(dict(version=1, source=SOURCE, jobs=list(entries.items())))


def _filename(job):
    return "-".join(map(str, job)) + ".json"


def _visit(path, job, expected=None, *, on_segment=None):
    data = _read(path, MAX_BYTES)
    _require(data)
    digest = sha256(data).hexdigest()
    _require(expected is None or digest == expected)

    def checked_segment(name, raw):
        _require(name == sha256(raw).hexdigest() + ".gws")
        on_segment(name, raw)

    # Only the segments referenced by a validated visit may enter the backup.
    # The descriptor's digest commits to the ordered list of segment digests.
    inspect_visit(data, path.parent, job, SOURCE,
                  on_segment=checked_segment if on_segment is not None else None)
    return data, digest


@contextmanager
def _destination(source, destination, subdir):
    # Exclusive creation even when another process races us. Publish the completion
    # marker (manifest or plan) last. Never recursively remove a user directory.
    target = Path(destination).absolute()
    _safe_name(target.name)
    target = _directory(target.parent) / target.name
    _require(not target.is_relative_to(source))
    target.mkdir(mode=0o700)
    with ExitStack() as cleanup:
        cleanup.callback(target.rmdir)
        folder = target / subdir
        folder.mkdir(mode=0o700)
        cleanup.callback(folder.rmdir)

        staged = {}

        def write(path, data):
            _publish(path, data)
            cleanup.callback(path.unlink, missing_ok=True)
            staged[path] = sha256(data).digest()

        def finish(marker, data):
            # A segment written early may have been corrupted while staging
            # the rest. Check the entire destination before making it usable.
            _require(_directory(target) == target and _directory(folder) == folder)
            _require(set(target.iterdir()) == {folder} and set(folder.iterdir()) == staged.keys())
            for path, digest in staged.items():
                raw = _read(path, MAX_BYTES)
                _require(raw and sha256(raw).digest() == digest)
            write(target / marker, data)
            _require(_read(target / marker, len(data)) == data)

        yield folder, write, finish
        cleanup.pop_all()


def create(board, destination):
    """Use a quiescent local copy. Return the digest to retain separately."""
    root = _directory(board)
    folder = _directory(root / SOURCE)
    jobs = _plan(root / "plan.json")
    _plan_bytes(jobs)  # The restored canonical plan must fit the board reader.
    expected = {_filename(job) for job in jobs}

    def inventory():
        names = set()
        for path in folder.iterdir():
            _safe_name(path.name)
            if path.suffix.lower() == ".json":
                names.add(path.name)
        return names

    files = inventory()
    _require(files and files <= expected)
    entries = {}
    with _destination(root, destination, "objects") as (objects, write, finish):
        def copy_segment(name, raw):
            write(objects / name, raw)

        for job in jobs:
            name = _filename(job)
            if name not in files:
                entries[job] = None
                continue
            data, digest = _visit(folder / name, job, on_segment=copy_segment)
            entries[job] = digest
            write(objects / (digest + ".json"), data)
        # Detect in-place replacements as well as additions/removals before
        # publishing. A second pass cannot substitute for a quiescent source.
        for job, digest in entries.items():
            if digest:
                _visit(folder / _filename(job), job, digest)
        _require(files == inventory() and list(jobs) == list(_plan(root / "plan.json")))
        raw = _manifest(entries)
        _require(len(raw) <= MANIFEST_LIMIT)
        finish("manifest.json", raw)
    return sha256(raw).hexdigest()


def _verified(root, digest):
    raw = _read(root / "manifest.json", MANIFEST_LIMIT)
    _require(raw and sha256(raw).hexdigest() == digest)
    record = json.loads(raw)
    _require(type(record) is dict and type(record.get("jobs")) is list)
    entries = {}
    for row in record["jobs"]:
        _require(type(row) is list and len(row) == 2 and type(row[0]) is list)
        job, value = _check_job(tuple(row[0])), row[1]
        _require(job not in entries)
        _require(value is None or (type(value) is str and re.fullmatch("[0-9a-f]{64}", value)))
        entries[job] = value
    _require(_manifest(entries) == raw)
    _plan_bytes(entries)
    _require({p.name for p in root.iterdir()} == {"manifest.json", "objects"})
    objects = _directory(root / "objects")
    names = {value + ".json" for value in entries.values() if value}

    def remember_segment(name, _raw):
        names.add(name)

    for job, value in entries.items():
        if value:
            _visit(objects / (value + ".json"), job, value, on_segment=remember_segment)
    _require(names and names == {p.name for p in objects.iterdir()})
    return entries


def verify(backup, digest):
    return sum(bool(value) for value in _verified(_directory(backup), digest).values())


def restore(backup, destination, digest):
    root = _directory(backup)
    entries = _verified(root, digest)
    with _destination(root, destination, SOURCE) as (folder, write, finish):
        def copy_segment(name, raw):
            write(folder / name, raw)

        for job, value in entries.items():
            if value:
                # Revalidate the bytes actually copied after preflight.
                data, _ = _visit(root / "objects" / (value + ".json"), job, value,
                                 on_segment=copy_segment)
                write(folder / _filename(job), data)
        finish("plan.json", _plan_bytes(entries))
    return sum(bool(value) for value in entries.values())


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Arguments invalides. Utilisez --help.\n")


def main(argv=None):
    parser = _Parser(description="Sauvegarde locale de visites synthétiques, sur une copie au repos.")
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("create", "verify", "restore"):
        command = commands.add_parser(name)
        command.add_argument("plan" if name == "create" else "backup", type=Path)
        if name != "verify":
            command.add_argument("destination", type=Path, help="Nouveau dossier, parent existant.")
        if name != "create":
            command.add_argument("sha256", help="Empreinte du manifeste fournie à la création.")
    args = parser.parse_args(argv)
    try:
        if args.action == "create":
            print(create(args.plan, args.destination))
        elif args.action == "verify":
            print("Visites vérifiées", verify(args.backup, args.sha256))
        else:
            print("Visites restaurées", restore(args.backup, args.destination, args.sha256))
    except FileExistsError:
        print("Destination existante. Choisissez un nouveau dossier.", file=sys.stderr)
        return 1
    except (OSError, ValueError, RecursionError, OverflowError, TypeError):
        print("Échec du contrôle. Vérifiez le contenu, l’empreinte et le stockage local.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
