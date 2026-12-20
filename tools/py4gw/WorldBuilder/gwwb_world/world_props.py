"""Map decor snapshots: the props of the map a recording enters, once per map.

Agents (characters, NPCs, objects you can target) are recorded in the world
session. Decor such as trees, lights or festival decorations is not an agent:
the host lists it as map props. This module reads that list once when a
recording opens a segment on a map, and keeps it in a separate private file,
``<sessions>/<source>/maps/<sha256>.json``, format ``gwwb-map-props`` v1. The
session format does not change.

Two host readings are kept side by side, never merged, because nothing proves
that their identifiers match:

- ``native``: PyMap.GetProps(), a documented binding: prop id, position,
  interactive flag and record count.
- ``context``: the Py4GW MapContext facade over the map props array: index,
  position, rotation, model file id, appearance and animation bits.

Field names follow the host. Their meaning beyond those names is not verified.
A part the host does not offer is ``unsupported``; one that fails is
``error``; an empty list with ``ok`` means the host listed no props. Values
that are not finite numbers are stored as null (unknown), never as zero.
Game-derived: these files stay on this computer and never enter Git.
"""
from hashlib import sha256
import json
import math
from pathlib import Path
import time

from .board import _check_path, _publish

FORMAT = "gwwb-map-props"
VERSION = 1
MAX_PROPS = 50000
MAX_BYTES = 32 * 1024 * 1024
FOLDER = "maps"


def _uint(value):
    return value if type(value) is int and 0 <= value < 2 ** 63 else None


def _num(value):
    if type(value) is int:
        return float(value)
    if type(value) is float and math.isfinite(value):
        return value
    return None


def _bool(value):
    return value if type(value) is bool else None


def read_native(pymap):
    """PyMap.GetProps() -> (status, rows)."""
    function = getattr(pymap, "GetProps", None)
    if not callable(function):
        return "unsupported", []
    try:
        raw = function()
        rows = []
        for item in raw:
            if len(rows) >= MAX_PROPS:
                return "truncated", rows
            prop_id, x, y, z, interactive, records = item
            rows.append(dict(prop_id=_uint(prop_id), x=_num(x), y=_num(y), z=_num(z),
                             interactive=_bool(interactive), rec_count=_uint(records)))
        return "ok", rows
    except Exception:
        return "error", []


def read_context(map_context, file_id=None):
    """Py4GW MapContext facade -> (status, rows).

    map_context is the facade class (get_context()). file_id is the facade's
    optional prop-to-file-id helper.
    """
    getter = getattr(map_context, "get_context", None)
    if not callable(getter):
        return "unsupported", []
    try:
        context = getter()
        props = getattr(context, "props", None) if context is not None else None
        if props is None:
            return "unsupported", []
        rows = []
        for prop in props.props:
            if len(rows) >= MAX_PROPS:
                return "truncated", rows
            position = prop.position
            fid = None
            if callable(file_id):
                try:
                    fid = _uint(file_id(prop))
                except Exception:
                    fid = None
            rows.append(dict(
                prop_index=_uint(prop.prop_index), x=_num(position.x), y=_num(position.y), z=_num(position.z),
                rotation=_num(prop.rotation_angle), model_file_id=_uint(prop.model_file_id),
                file_id=fid or None, interactive=bool(prop.interactive_model_ptr),
                appearance_bitmap=_uint(prop.appearance_bitmap), animation_bits=_uint(prop.animation_bits)))
        return "ok", rows
    except Exception:
        return "error", []


class HostProps:
    """Live reader built inside Py4GW. Each call reads the current map once."""

    def __init__(self, pymap=None, map_context=None, file_id=None, clock=time.perf_counter):
        self.pymap, self.map_context, self.file_id, self.clock = pymap, map_context, file_id, clock

    @classmethod
    def from_host(cls, pymap):
        map_context = file_id = None
        try:
            from Py4GWCoreLib.native_src.context import MapContext as module
            map_context = getattr(module, "MapContext", None)
            file_id = getattr(module, "_get_prop_model_file_id", None)
        except Exception:
            pass
        return cls(pymap, map_context, file_id)

    def __call__(self):
        started = self.clock()
        native = read_native(self.pymap)
        context = read_context(self.map_context, self.file_id)
        read_ms = max(0.0, (self.clock() - started) * 1000.0)
        return dict(native=native, context=context, read_ms=round(read_ms, 3))


def snapshot(map_id, *, source, session, span, t_ms, parts):
    """Canonical bytes of one snapshot. Raises ValueError on invalid input."""
    if not (type(map_id) is int and map_id > 0 and type(span) is int and span > 0
            and type(t_ms) is int and t_ms >= 0 and type(session) is str and type(source) is str):
        raise ValueError("Invalid map props")
    body = dict(format=FORMAT, version=VERSION, source=source, session=session, span=span, t_ms=t_ms,
                map_id=map_id, read_ms=_num(parts.get("read_ms")))
    for name in ("native", "context"):
        status, rows = parts.get(name, ("unsupported", []))
        if status not in ("ok", "truncated", "unsupported", "error") or type(rows) is not list:
            raise ValueError("Invalid map props")
        body[name] = dict(status=status, count=len(rows), props=rows)
    data = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False,
                      ensure_ascii=True).encode("ascii")
    if len(data) > MAX_BYTES:
        raise ValueError("Map props too large")
    return data


def write(root, data):
    """Publish under <root>/maps/<sha256>.json. Idempotent. Returns the path."""
    folder = Path(root) / FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    if not _check_path(folder, directory=True):
        raise OSError("Invalid folder")
    path = folder / (sha256(data).hexdigest() + ".json")
    if not path.exists():
        _publish(path, data)
    return path


def load(path):
    """Read one snapshot back, checking its name and format."""
    path = Path(path)
    data = path.read_bytes()
    if len(data) > MAX_BYTES or path.suffix != ".json" or path.stem != sha256(data).hexdigest():
        raise ValueError("Invalid map props")
    body = json.loads(data.decode("ascii"))
    if type(body) is not dict or body.get("format") != FORMAT or body.get("version") != VERSION:
        raise ValueError("Invalid map props")
    for name in ("native", "context"):
        part = body.get(name)
        if type(part) is not dict or type(part.get("props")) is not list or part.get("count") != len(part["props"]):
            raise ValueError("Invalid map props")
    return body


def list_snapshots(root):
    folder = Path(root) / FOLDER
    if not _check_path(folder, directory=True):
        return []
    return sorted(path for path in folder.glob("*.json") if len(path.stem) == 64)
