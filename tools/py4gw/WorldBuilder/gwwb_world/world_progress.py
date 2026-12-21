"""Player quest log and story progress during a span: gwwb-progress v1 (ADR 0007).

Some quests and story missions change a map's population, sometimes the whole
region (Winds of Change in Cantha), sometimes after the quest has left the log.
To learn later which quest changes what, the recorder keeps, beside the
session, what the host says about the player's progress when a span opens and
each time it changes: ``<sessions>/<source>/progress/<sha256>.json``. The
session format does not change (same pattern as the span clock, ADR 0003).

Only numbers are kept: quest ids, log state, the maps the quest names, its
marker position and flags, the active quest id, and the host's mission
completion bitmaps as raw 32-bit words. No quest, NPC or location text.

Unknown stays unknown: a host part that is missing or fails is ``null`` with a
status, never an empty log. An empty log read from the host is a real empty log.
What the host does not expose (quests completed and gone from the log) is not
recorded: the mission bitmaps are the only trace of past progress.
"""
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import time

from .board import _check_path, _publish

FORMAT = "gwwb-progress"
VERSION = 1
FOLDER = "progress"
MAX_BYTES = 32768
MAX_QUESTS = 64
MAX_WORDS = 64
STATUSES = ("read", "unavailable", "error")
MISSION_KEYS = ("completed", "bonus", "completed_hm", "bonus_hm")
QUEST_KEYS = {"id", "state", "map_from", "map_to", "marker", "completed", "primary", "area_primary",
              "mission", "here"}
KEYS = {"format", "version", "source", "session", "span", "t_ms", "map_id", "quest_log", "active", "quests",
        "missions", *MISSION_KEYS}
_SESSION = re.compile(r"^[0-9a-f]{32}$")
_SOURCE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_U32 = 0xFFFFFFFF


def _uint(value, limit=_U32):
    return value if type(value) is int and 0 <= value <= limit else None


def _flag(value):
    return value if type(value) is bool else None


def _coord(value):
    if type(value) in (int, float) and math.isfinite(value) and abs(value) < 1e7:
        return round(float(value), 2)
    return None


def _quest(data, map_id):
    """One host quest entry -> numbers only, or None when it has no valid id."""
    quest_id = _uint(getattr(data, "quest_id", None))
    if not quest_id:
        return None
    map_from, map_to = _uint(getattr(data, "map_from", None)), _uint(getattr(data, "map_to", None))
    x, y = _coord(getattr(data, "marker_x", None)), _coord(getattr(data, "marker_y", None))
    return dict(id=quest_id, state=_uint(getattr(data, "log_state", None)), map_from=map_from, map_to=map_to,
                marker=None if x is None or y is None else [x, y],
                completed=_flag(getattr(data, "is_completed", None)),
                primary=_flag(getattr(data, "is_primary", None)),
                area_primary=_flag(getattr(data, "is_area_primary", None)),
                mission=_flag(getattr(data, "is_current_mission_quest", None)),
                here=map_id is not None and map_id in (map_from, map_to))


def _words(value):
    if type(value) not in (list, tuple) or not value or len(value) > MAX_WORDS:
        return None
    words = [_uint(word) for word in value]
    return None if None in words else words


class HostProgress:
    """Live reader built inside Py4GW. Each call reads the log and bitmaps once."""

    def __init__(self, quest=None, player=None, clock=time.perf_counter):
        self.quest, self.player, self.clock = quest, player, clock

    @classmethod
    def from_host(cls, host):
        return cls(getattr(host, "Quest", None), getattr(host, "Player", None))

    def __call__(self, map_id):
        started = self.clock()
        parts: dict = dict(quest_log="unavailable", active=None, quests=None, missions="unavailable",
                     **dict.fromkeys(MISSION_KEYS))
        if self.quest is not None:
            try:
                log = self.quest.GetQuestLog()
                if type(log) not in (list, tuple) or len(log) > MAX_QUESTS:
                    raise ValueError
                quests = [_quest(entry, map_id) for entry in log]
                parts["quests"] = sorted((q for q in quests if q is not None), key=lambda q: q["id"])
                parts["active"] = _uint(self.quest.GetActiveQuest()) or None
                parts["quest_log"] = "read"
            except Exception:
                parts.update(quest_log="error", quests=None, active=None)
        if self.player is not None:
            try:
                getters = ("GetMissionsCompleted", "GetMissionsBonusCompleted", "GetMissionsCompletedHM",
                           "GetMissionsBonusCompletedHM")
                values = {key: _words(getattr(self.player, name)()) for key, name in zip(MISSION_KEYS, getters)}
                # The host returns [] when its context is missing: unknown, not "nothing completed".
                if all(value is None for value in values.values()):
                    parts["missions"] = "unavailable"
                else:
                    parts.update(values, missions="read")
            except Exception:
                parts.update(dict.fromkeys(MISSION_KEYS), missions="error")
        read_ms = max(0.0, (self.clock() - started) * 1000.0)
        return parts, round(read_ms, 3)


def _check(body):
    if not (type(body) is dict and set(body) == KEYS and body["format"] == FORMAT and body["version"] == VERSION
            and type(body["source"]) is str and _SOURCE.match(body["source"])
            and type(body["session"]) is str and _SESSION.match(body["session"])
            and type(body["span"]) is int and body["span"] >= 1
            and type(body["t_ms"]) is int and body["t_ms"] >= 0
            and type(body["map_id"]) is int and body["map_id"] >= 1
            and body["quest_log"] in STATUSES and body["missions"] in STATUSES):
        raise ValueError("Invalid progress record")
    quests, active = body["quests"], body["active"]
    if body["quest_log"] == "read":
        if type(quests) is not list or len(quests) > MAX_QUESTS:
            raise ValueError("Invalid progress record")
        ids = []
        for quest in quests:
            if not (type(quest) is dict and set(quest) == QUEST_KEYS and _uint(quest["id"])
                    and all(quest[k] is None or _uint(quest[k]) is not None for k in ("state", "map_from", "map_to"))
                    and all(quest[k] is None or type(quest[k]) is bool
                            for k in ("completed", "primary", "area_primary", "mission"))
                    and type(quest["here"]) is bool
                    and (quest["marker"] is None or (type(quest["marker"]) is list and len(quest["marker"]) == 2
                                                    and all(_coord(v) == v for v in quest["marker"])))):
                raise ValueError("Invalid progress record")
            ids.append(quest["id"])
        if ids != sorted(set(ids)) or not (active is None or _uint(active)):
            raise ValueError("Invalid progress record")
    elif quests is not None or active is not None:
        raise ValueError("Invalid progress record")
    for key in MISSION_KEYS:
        value = body[key]
        if body["missions"] != "read" and value is not None:
            raise ValueError("Invalid progress record")
        if value is not None and _words(value) != value:
            raise ValueError("Invalid progress record")
    if body["missions"] == "read" and all(body[key] is None for key in MISSION_KEYS):
        raise ValueError("Invalid progress record")
    return body


def record(*, source, session, span, t_ms, map_id, parts):
    """Canonical bytes of one record. Raises ValueError on invalid input."""
    if type(parts) is not dict:
        raise ValueError("Invalid progress record")
    body = _check(dict(format=FORMAT, version=VERSION, source=source, session=session, span=span, t_ms=t_ms,
                       map_id=map_id, **{key: parts.get(key) for key in KEYS - {
                           "format", "version", "source", "session", "span", "t_ms", "map_id"}}))
    data = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    if len(data) > MAX_BYTES:
        raise ValueError("Invalid progress record")
    return data


def content(parts):
    """What makes two reads the same progress, whatever their time."""
    return json.dumps(parts, sort_keys=True, separators=(",", ":")) if type(parts) is dict else None


def write(root, data):
    """Publish under <root>/progress/<sha256>.json. Idempotent. Returns the path."""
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
        raise ValueError("Invalid progress record")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or path.suffix != ".json" or path.stem != sha256(data).hexdigest():
        raise ValueError("Invalid progress record")
    try:
        body = json.loads(data.decode("ascii"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("Invalid progress record") from None
    return _check(body)


def list_records(root):
    folder = Path(root) / FOLDER
    if not _check_path(folder, directory=True):
        return []
    return sorted(path for path in folder.glob("*.json") if len(path.stem) == 64)


def index(root):
    """All records of a session folder -> ({(session, span): [records by t_ms]}, conflicts, skipped).

    Two different records at the same span and time are a conflict: that span
    is left out, so its progress reads as unknown, never as one of the two.
    """
    found, conflicts, skipped = {}, set(), 0
    for path in list_records(root):
        try:
            body = load(path)
        except (OSError, ValueError):
            skipped += 1
            continue
        key = (body["session"], body["span"])
        times = found.setdefault(key, {})
        if body["t_ms"] in times and times[body["t_ms"]] != body:
            conflicts.add(key)
        times.setdefault(body["t_ms"], body)
    for key in conflicts:
        del found[key]
    return {key: [times[t] for t in sorted(times)] for key, times in found.items()}, len(conflicts), skipped
