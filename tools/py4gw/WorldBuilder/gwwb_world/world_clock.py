"""Wall-clock start of each recording span: gwwb-span-clock v1 (ADR 0003, option D).

A world session carries no wall date: its times count from the start of the
recording. Festival windows are dates. When the recorder opens a span and its
source offers a wall clock (the in-game Reforged source does, synthetic ones
do not), it keeps the computer's UTC time in a separate private file,
``<sessions>/<source>/clock/<sha256>.json``. The session format does not change.

- ``utc`` is floored to the minute (``YYYY-MM-DDTHH:MMZ``). The calendar
  boundary margin is far wider than that, and a coarser time says less about
  the player.
- ``clock`` is ``system`` (read from the computer clock, which nothing here
  verifies), ``implausible`` (outside 28 April 2005 .. 2100) or ``error``. Only
  ``system`` carries a time. Unknown stays null, never a default date.

The time someone played is personal: these files stay on this computer and
never enter Git, issues or shared outputs. Reports keep only the derived
calendar key.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import re

from .board import _check_path, _publish

FORMAT = "gwwb-span-clock"
VERSION = 1
FOLDER = "clock"
MAX_BYTES = 4096
EARLIEST = datetime(2005, 4, 28, tzinfo=timezone.utc).timestamp()   # Guild Wars release.
LATEST = datetime(2100, 1, 1, tzinfo=timezone.utc).timestamp()
STATUSES = ("system", "implausible", "error")
KEYS = {"format", "version", "source", "session", "span", "t_ms", "clock", "utc"}
_UTC = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\dZ$")
_SESSION = re.compile(r"^[0-9a-f]{32}$")
_SOURCE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def read(utc_now):
    """Call the source's wall clock once -> (status, utc text or None). Never raises."""
    try:
        seconds = utc_now()
    except Exception:
        return "error", None
    if type(seconds) not in (int, float) or not math.isfinite(seconds):
        return "error", None
    if not EARLIEST <= seconds < LATEST:
        return "implausible", None
    return "system", datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def parse(text):
    """UTC text of a record -> aware datetime. Raises ValueError."""
    if type(text) is not str or not _UTC.match(text):
        raise ValueError("Invalid span clock")
    return datetime.strptime(text, "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)


def _check(body):
    if not (type(body) is dict and set(body) == KEYS and body["format"] == FORMAT and body["version"] == VERSION
            and type(body["source"]) is str and _SOURCE.match(body["source"])
            and type(body["session"]) is str and _SESSION.match(body["session"])
            and type(body["span"]) is int and body["span"] >= 1
            and type(body["t_ms"]) is int and body["t_ms"] >= 0
            and body["clock"] in STATUSES and (body["utc"] is None) == (body["clock"] != "system")):
        raise ValueError("Invalid span clock")
    if body["utc"] is not None:
        value = parse(body["utc"]).timestamp()
        if not EARLIEST <= value < LATEST:
            raise ValueError("Invalid span clock")
    return body


def record(*, source, session, span, t_ms, status, utc):
    """Canonical bytes of one record. Raises ValueError on invalid input."""
    body = _check(dict(format=FORMAT, version=VERSION, source=source, session=session, span=span, t_ms=t_ms,
                       clock=status, utc=utc))
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def write(root, data):
    """Publish under <root>/clock/<sha256>.json. Idempotent. Returns the path."""
    folder = Path(root) / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    if not _check_path(folder, directory=True):
        raise OSError("Invalid folder")
    path = folder / (sha256(data).hexdigest() + ".json")
    if not path.exists():
        _publish(path, data)
    return path


def load(path):
    """Read one record back, checking its name and every field."""
    path = Path(path)
    if not _check_path(path):
        raise ValueError("Invalid span clock")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or path.suffix != ".json" or path.stem != sha256(data).hexdigest():
        raise ValueError("Invalid span clock")
    try:
        body = json.loads(data.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Invalid span clock") from None
    return _check(body)


def list_records(root):
    folder = Path(root) / FOLDER
    if not _check_path(folder, directory=True):
        return []
    return sorted(path for path in folder.glob("*.json") if len(path.stem) == 64)


def index(root):
    """All records of a session folder -> (records by (session, span), conflicts, skipped).

    Two different records for one span are a conflict: that span is left out,
    so it reads as unknown, never as one of the two times.
    """
    found, conflicts, skipped = {}, set(), 0
    for path in list_records(root):
        try:
            body = load(path)
        except (OSError, ValueError):
            skipped += 1
            continue
        key = (body["session"], body["span"])
        if key in found and found[key] != body:
            conflicts.add(key)
        found.setdefault(key, body)
    for key in conflicts:
        del found[key]
    return found, len(conflicts), skipped
