"""Explored areas for the in-game mission map. Stdlib only, no host import.

Three layers per map, in host XY units on the 256-unit coverage grid
(``exploration.DEFAULT_GRID``):

- walked: cells crossed by the local character in saved recordings, with the
  exploration rules (plausible steps only, never a corridor across a teleport).
- compass: cells inside the compass radius a span declared, and not walked.
  A declared radius is a host constant, not verified sight.
- new: cells walked in the recording in progress and in no saved recording.

Nothing else is painted. An undrawn cell is unknown: never "unexplored",
never "unreachable". The mission map is flat, so the layers merge every host
plane of the map. A plane is not a floor (see docs/exploration-mask.md); the
offline coverage map keeps planes apart.

Each saved recording is scanned once: its cells per map are kept in a private
cache file named by the recording's digest (``gwwb-map-layer-cache`` v1, under
``<home>/cache/map-layer/<source>``). A recording never changes under its
digest, and a cache made with other rules or another grid is ignored and
rebuilt. The cache is derived data: deleting it only costs time.

The painter is duck-typed (``set_layers``, ``clear``, ``draw``): the Py4GW one
lives in ``world_overlay_host``, tests use a fake. Saved recordings are read on
a worker thread, once per map, and again after a new recording is saved.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import time

from . import exploration
from .world_coverage import _candidates, _session

CACHE_FORMAT = "gwwb-map-layer-cache"
CACHE_VERSION = 1
MAX_CACHE = 16 * 1024 * 1024

FORMAT_ERROR = "Invalid world session"
MAX_SESSIONS = 500
MAX_MANIFEST = 4 * 1024 * 1024
MAX_RECTS = 20000
LAYERS = ("compass", "walked", "new")
# RGBA 0-255. Teal and gold match the widget; compass is faint on purpose.
COLORS = dict(compass=(150, 200, 255, 40), walked=(110, 230, 205, 105), new=(255, 207, 110, 150))
_MESSAGES = dict(
    failed="The map layer stopped: Py4GW could not draw it. Recording is not affected.",
    unavailable="The map layer needs Py4GW Reforged.",
)


# Reading saved recordings -----------------------------------------------------


def _cells_by_map(item):
    """{map_id: (walked, compass)} of one scanned recording, every plane merged."""
    result = {}
    for (scope_map, _plane), scope in item["scopes"].items():
        walked, compass = result.setdefault(scope_map, (set(), set()))
        for cell, evidence in scope["cells"].items():
            if evidence["t"]:
                walked.add(cell)
            elif evidence["p"]:
                compass.add(cell)
    return result


def _cache_header():
    return dict(format=CACHE_FORMAT, version=CACHE_VERSION, grid=exploration.DEFAULT_GRID.record(),
                rules=dict(exploration.RULES))


def _cells(value):
    if type(value) is not list:
        raise ValueError(FORMAT_ERROR)
    cells = set()
    for pair in value:
        if type(pair) is not list or len(pair) != 2 or any(type(v) is not int for v in pair):
            raise ValueError(FORMAT_ERROR)
        cells.add((pair[0], pair[1]))
    return cells


def _load_cache(path, session):
    """(session, maps) from a cache file, or None when it is missing or does not match."""
    try:
        with open(path, "rb") as stream:
            data = stream.read(MAX_CACHE + 1)
        if len(data) > MAX_CACHE:
            return None
        document = json.loads(data.decode("utf-8"))
        header = _cache_header()
        if type(document) is not dict or any(document.get(k) != v for k, v in header.items()):
            return None
        if document.get("session") != session or type(document.get("maps")) is not list:
            return None
        maps = {}
        for entry in document["maps"]:
            if type(entry) is not dict or type(entry.get("map_id")) not in (int, type(None)):
                return None
            maps[entry["map_id"]] = (_cells(entry["walked"]), _cells(entry["compass"]))
        return maps
    except (OSError, ValueError, KeyError, TypeError, UnicodeDecodeError):
        return None


def _save_cache(path, session, maps):
    """Best effort and atomic. A failure only means a slower next read."""
    document = dict(_cache_header(), session=session, maps=[
        dict(map_id=map_id, walked=sorted(map(list, walked)), compass=sorted(map(list, compass)))
        for map_id, (walked, compass) in sorted(maps.items(), key=lambda kv: (kv[0] is None, kv[0] or 0))])
    temp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp.write_bytes(json.dumps(document, sort_keys=True, separators=(",", ":")).encode("ascii"))
        os.replace(temp, path)
    except OSError:
        try:
            temp.unlink()
        except OSError:
            pass


def _session_of(path):
    with open(path, "rb") as stream:
        data = stream.read(MAX_MANIFEST + 1)
    if len(data) > MAX_MANIFEST:
        raise ValueError(FORMAT_ERROR)
    record = json.loads(data.decode("utf-8"))
    return record["session"], {span["map_id"] for span in record["summary"]["spans"]}


def read_history(sessions_root, map_id, *, max_sessions=MAX_SESSIONS, cache_dir=None):
    """Walked and compass cells of ``map_id`` in the saved recordings of one source folder.

    Saved manifests come first, then partial ones of sessions that were never
    saved, as in ``world_coverage.build_local_map``. A recording that cannot be
    read is skipped and counted, never fatal. At most ``max_sessions``
    recordings of this map are read; the rest are counted in ``omitted``.
    With ``cache_dir``, a saved recording is scanned once and later read from
    its cache file. The recordings themselves are only ever read.
    """
    started = time.perf_counter()
    walked, compass = set(), set()
    sessions = skipped = omitted = cached = 0
    saved = set()
    for path, allow_partial in _candidates(sessions_root):
        maps = None
        try:
            if not allow_partial:
                session, spans = _session_of(path)
                if map_id not in spans:
                    saved.add(session)
                    continue
        except Exception:
            skipped += 1
            continue
        if sessions >= max_sessions:
            omitted += 1
            continue
        cache = None if allow_partial or cache_dir is None else Path(cache_dir) / path.name
        if cache is not None:
            maps = _load_cache(cache, session)
            cached += maps is not None
        if maps is None:
            try:
                record, item, _ = _session(path, allow_partial)
            except Exception:  # One damaged recording never hides the others.
                skipped += 1
                continue
            if allow_partial and record.get("session") in saved:
                continue
            maps = _cells_by_map(item)
            if cache is not None:
                _save_cache(cache, record.get("session"), maps)
        if not allow_partial:
            saved.add(session)
        own_walked, own_compass = maps.get(map_id, (set(), set()))
        walked |= own_walked
        compass |= own_compass
        sessions += bool(own_walked)
    compass -= walked
    return dict(map_id=map_id, walked=frozenset(walked), compass=frozenset(compass), sessions=sessions,
                skipped=skipped, omitted=omitted, cached=cached,
                read_ms=(time.perf_counter() - started) * 1000)


# Geometry -------------------------------------------------------------------------


def rectangles(cells, limit=MAX_RECTS):
    """Merge cells into axis-aligned rectangles (i0, j0, i1, j1), ends exclusive.

    Runs of a row are merged first, then identical runs of consecutive rows.
    Deterministic. Returns (rectangles, truncated).
    """
    rows = {}
    for i, j in cells:
        rows.setdefault(j, []).append(i)
    runs = {}
    for j, columns in rows.items():
        columns.sort()
        start = previous = columns[0]
        spans = []
        for i in columns[1:]:
            if i != previous + 1:
                spans.append((start, previous + 1))
                start = i
            previous = i
        spans.append((start, previous + 1))
        runs[j] = spans
    open_, done = {}, []
    for j in sorted(runs):
        current = {}
        for span in runs[j]:
            top = open_.pop(span, None)
            if top is not None and top[1] == j:
                current[span] = (top[0], j + 1)
            else:
                if top is not None:
                    done.append((span[0], top[0], span[1], top[1]))
                current[span] = (j, j + 1)
        done.extend((i0, j0, i1, j1) for (i0, i1), (j0, j1) in open_.items())
        open_ = current
    done.extend((i0, j0, i1, j1) for (i0, i1), (j0, j1) in open_.items())
    done.sort(key=lambda r: (r[1], r[0]))
    return done[:limit], len(done) > limit


def polygons(rects, grid=exploration.DEFAULT_GRID):
    """Quads in host XY units, corners in a fixed winding."""
    s, (ox, oy) = grid.size, grid.origin
    return [((ox + i0 * s, oy + j0 * s), (ox + i1 * s, oy + j0 * s), (ox + i1 * s, oy + j1 * s), (ox + i0 * s, oy + j1 * s))
            for i0, j0, i1, j1 in rects]


# Recording in progress -------------------------------------------------------------


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


class LiveTrail:
    """Cells walked in the recording in progress, with the exploration step rules."""

    def __init__(self, grid=exploration.DEFAULT_GRID, rules=exploration.RULES):
        self.grid, self.rules = grid, rules
        self.reset()

    def reset(self):
        self.cells = {}
        self.previous = None

    def add(self, map_id, t_ms, track_id, x, y, plane, interval_ms):
        """Record one self sample. Returns True when a new cell of ``map_id`` appears."""
        if not (type(map_id) is int and _finite(x) and _finite(y) and type(t_ms) is int
                and type(interval_ms) is int and interval_ms > 0):
            self.previous = None
            return False
        plane = plane if type(plane) is int and plane >= 0 else None
        cells = self.cells.setdefault(map_id, set())
        before = len(cells)
        cells.add(self.grid.cell(x, y))
        last, rules = self.previous, self.rules
        if (last is not None and last[0] == map_id and last[2] == track_id and last[5] == plane
                and plane is not None):
            dt = t_ms - last[1]
            distance = math.hypot(x - last[3], y - last[4])
            if 0 < dt <= rules["max_step_intervals"] * interval_ms and distance * 1000 <= rules["max_speed"] * dt:
                cells.update(self.grid.segment((last[3], last[4]), (x, y)))
        self.previous = (map_id, t_ms, track_id, x, y, plane)
        return len(cells) > before


# Orchestration --------------------------------------------------------------------


class ExplorationOverlay:
    """Keeps the painter's layers in step with the current map and recordings."""

    def __init__(self, sessions_root, painter, *, enabled=True, pool=None, cache_dir=None):
        self.root = sessions_root
        self.cache_dir = cache_dir
        self.painter = painter
        self.enabled = enabled and painter is not None
        self.failure = None if painter is not None else _MESSAGES["unavailable"]
        self.trail = LiveTrail()
        self.history = {}
        self._pool = pool
        self._owns_pool = pool is None
        self._job = None
        self._job_map = None
        self._generation = self._job_generation = 0
        self._map = None
        self._shown = None
        self._sessions = None
        self._seq = None
        self._was_recording = False
        self.counts = dict(compass=0, walked=0, new=0)
        self.rects = 0
        self.truncated = False
        self.slowest_draw_ms = 0.0

    # Inputs ----------------------------------------------------------------------

    def set_enabled(self, enabled):
        enabled = bool(enabled) and self.painter is not None and self.failure is None
        if enabled == self.enabled:
            return
        self.enabled = enabled
        self._shown = None
        if not enabled:
            self._clear()

    def tick(self, recorder):
        """Main thread, once per host update. Never raises into the recorder."""
        if recorder is None:
            return
        try:
            self._tick(recorder)
        except Exception:
            self._fail()

    def _tick(self, recorder):
        recording = recorder.recording is True
        if recording and not self._was_recording:
            self.trail.reset()
            self._shown = self._seq = None
        self._was_recording = recording
        saved = len(recorder.sessions)
        if saved != self._sessions:
            if self._sessions is not None:
                # A read still running predates the new recording: its result is dropped.
                self.history.clear()
                self._generation += 1
                self._shown = None
            self._sessions = saved
        sample = getattr(recorder, "last_self", None)
        seq = getattr(recorder, "self_seq", None)
        grew = False
        if recording and sample is not None and seq != self._seq:
            grew = self.trail.add(*sample)
        self._seq = seq
        self._map = recorder.current_map if recorder.ready and type(recorder.current_map) is int else None
        self._collect()
        if not self.enabled or self._map is None:
            return
        if self._map not in self.history:
            self._request(self._map)
        if self._shown != self._map or (grew and sample[0] == self._map):
            self._push(self._map)

    def _request(self, map_id):
        if self._job is not None:
            return
        if self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="GWWB-map-layer")
        self._job_map, self._job_generation = map_id, self._generation
        self._job = self._pool.submit(read_history, self.root, map_id, cache_dir=self.cache_dir)

    def _collect(self):
        job = self._job
        if job is None or not job.done():
            return
        self._job, map_id = None, self._job_map
        if self._job_generation != self._generation:
            return
        try:
            result = job.result()
        except Exception:
            result = dict(map_id=map_id, walked=frozenset(), compass=frozenset(), sessions=0, skipped=1,
                          omitted=0, cached=0, read_ms=None)
        result["rects"] = {name: rectangles(result[name]) for name in ("walked", "compass")}
        self.history[map_id] = result
        if map_id == self._map:
            self._shown = None

    def _push(self, map_id):
        history = self.history.get(map_id)
        walked = history["walked"] if history else frozenset()
        new_cells = self.trail.cells.get(map_id, set()) - walked
        layers, total, truncated = [], 0, False
        for name in LAYERS:
            if name == "new":
                rects, cut = rectangles(new_cells)
                count = len(new_cells)
            elif history is None:
                rects, cut, count = [], False, 0
            else:
                (rects, cut), count = history["rects"][name], len(history[name])
            self.counts[name] = count if history is not None or name == "new" else None
            total += len(rects)
            truncated = truncated or cut
            layers.append((name, polygons(rects), COLORS[name]))
        self.rects, self.truncated = total, truncated
        self.painter.set_layers(map_id, layers)
        self._shown = map_id

    # Drawing ------------------------------------------------------------------------

    def draw(self):
        """Render thread, once per frame, after the window."""
        if not self.enabled or self._shown is None or self._shown != self._map:
            return
        started = time.perf_counter()
        try:
            drawn = self.painter.draw(self._map)
        except Exception:
            self._fail()
            return
        if drawn:
            self.slowest_draw_ms = max(self.slowest_draw_ms, (time.perf_counter() - started) * 1000)

    def _clear(self):
        try:
            self.painter.clear()
        except Exception:
            pass

    def _fail(self):
        self.enabled = False
        self.failure = _MESSAGES["failed"]
        self._shown = None
        if self.painter is not None:
            self._clear()

    def state(self):
        history = self.history.get(self._map) if self._map is not None else None
        return dict(
            overlay_available=self.painter is not None, overlay_enabled=self.enabled,
            overlay_message=self.failure,
            overlay_loading=self.enabled and self._map is not None and history is None,
            overlay_walked=self.counts["walked"] if history else None,
            overlay_compass=self.counts["compass"] if history else None,
            overlay_new=len(self.trail.cells.get(self._map, set()) - (history["walked"] if history else frozenset()))
            if self._map is not None else None,
            overlay_sessions=history["sessions"] if history else None,
            overlay_skipped=history["skipped"] if history else None,
            overlay_read_ms=history["read_ms"] if history else None,
            overlay_rects=self.rects, overlay_truncated=self.truncated,
            overlay_draw_ms=self.slowest_draw_ms,
        )

    def close(self):
        if self._pool is not None and self._owns_pool:
            self._pool.shutdown(wait=False, cancel_futures=True)
        self._pool = self._job = None
        if self.painter is not None:
            self._clear()
