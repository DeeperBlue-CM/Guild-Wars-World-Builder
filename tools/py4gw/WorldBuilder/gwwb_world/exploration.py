"""Exploration mask (R4) and shareable coverage summary (R5 start). Stdlib only.

Input rows are those of ``world_store.load_session``: span rows, decoded
frames and break rows, in order. Every layer is kept per scope, one scope per
(map_id, plane) pair. ``plane`` is the host value of the agent state, never a
floor number and never assumed equal to a pathing ``zplane``. An unknown map
or plane is its own scope and never fills a known one.

Layers and what they establish:

- traversed: cells of sampled local-character positions, plus the cells of a
  straight segment between two consecutive samples of the same self track,
  span and plane, only when the step is plausible (see RULES).
- potential: cells lying entirely inside the compass radius declared by the
  span around a self sample. A declared radius is a host constant, not
  verified visibility. No radius, no potential cells.
- observed: cells holding a position of a non-self track, per kind. Never
  proof that the player walked there.
- needs revisit, new contribution and coverage percent are derived, never
  stored (see ``scope_layers`` and ``coverage``).

The summary keeps cells and evidence references only: no timestamps, no
ordering, no trajectories, no track identifiers, no names.
"""
from hashlib import sha256
import json
import math

from .coverage import CELL_SIZE
from .world_schema import BREAKS, COMPASS_STATUS, KINDS

FORMAT = "gwwb-coverage"
VERSION = 1
MAX_BYTES = 64 * 1024 * 1024
MAX_MASK_CELLS = 4_000_000

# Provisional thresholds, all unverified in game. Changing any of them is a new
# rules version: summaries computed with other rules are never merged.
RULES = dict(
    version=1,
    # Units per second. About 3.5 times the community-reported base run speed
    # (~288 units/s). A faster step is a teleport, a shadow step or a bad sample.
    max_speed=1000.0,
    # A step longer than this many nominal span intervals is never connected.
    # Mirrors the recorder's GAP_FACTOR, which already breaks longer gaps.
    max_step_intervals=3,
    # Total traversal dwell below which a cell needs another visit.
    low_dwell_ms=1000,
    # Independent contributions with traversal that clear gap and risk reasons.
    confirmations=2,
    # A compass radius above this many cells is treated as unknown.
    max_potential_radius_cells=64,
    # Share of traversed cells outside the mapped reachable mask above which the
    # agent plane to pathing zplane mapping is treated as a mismatch.
    mismatch_ratio=0.1,
)
GAP_BREAKS = ("gap", "clock", "source_error")
POTENTIAL_STATUS = COMPASS_STATUS + ("unknown",)
OBSERVED_KINDS = tuple(sorted(k for k in KINDS if k != "self"))
STATUSES = ("complete", "partial")
REASONS = ("map_unknown", "plane_unknown", "low_dwell", "gap", "source_risk", "range_unverified")
_CLEARABLE = ("low_dwell", "gap", "source_risk")
_CELL_KEYS = {"i", "j", "traversed", "potential", "observed", "dwell_ms", "gap", "source_risk"}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(data):
    """Contribution reference: SHA-256 of the exact manifest bytes."""
    return sha256(data).hexdigest()


def _need(condition, message="Invalid coverage summary"):
    if not condition:
        raise ValueError(message)


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value) and abs(value) < 2**53


def _hex64(value):
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _uint(value, minimum=0):
    return type(value) is int and minimum <= value < 2**63


def _sort_key(key):
    map_id, plane = key
    return (map_id is None, map_id or 0, plane is None, plane or 0)


# Grid ------------------------------------------------------------------------


class Grid:
    """Axis-aligned square cells in host XY units.

    Cell (i, j) spans [ox + i*s, ox + (i+1)*s) x [oy + j*s, oy + (j+1)*s).
    With the default origin and size this equals the 256-unit grid of
    coverage.py exactly (division by a power of two is exact).
    """

    def __init__(self, cell_size=CELL_SIZE, origin=(0, 0)):
        _need(_finite(cell_size) and 0 < cell_size <= 1e6, "Invalid grid")
        _need(type(origin) in (list, tuple) and len(origin) == 2 and all(map(_finite, origin)), "Invalid grid")
        self.size = cell_size
        self.origin = (origin[0], origin[1])

    def record(self):
        return dict(cell_size=self.size, origin=list(self.origin))

    def cell(self, x, y):
        return (math.floor((x - self.origin[0]) / self.size), math.floor((y - self.origin[1]) / self.size))

    def segment(self, a, b):
        """Cells crossed by the closed segment a-b, in order, without repeats.

        A segment through a grid corner steps diagonally: the two side cells
        touch it at a single point only and are not counted.
        """
        s, (ox, oy) = self.size, self.origin
        gx0, gy0, gx1, gy1 = (a[0] - ox) / s, (a[1] - oy) / s, (b[0] - ox) / s, (b[1] - oy) / s
        i, j = math.floor(gx0), math.floor(gy0)
        ie, je = math.floor(gx1), math.floor(gy1)
        cells = [(i, j)]
        left_i, left_j = abs(ie - i), abs(je - j)
        si, sj = (1 if ie > i else -1), (1 if je > j else -1)
        dx, dy = gx1 - gx0, gy1 - gy0
        tx = ((i + 1 if si > 0 else i) - gx0) / dx if left_i else math.inf
        ty = ((j + 1 if sj > 0 else j) - gy0) / dy if left_j else math.inf
        ddx = abs(1 / dx) if left_i else math.inf
        ddy = abs(1 / dy) if left_j else math.inf
        while left_i or left_j:
            if left_i and (not left_j or tx < ty):
                i, tx, left_i = i + si, tx + ddx, left_i - 1
            elif left_j and (not left_i or ty < tx):
                j, ty, left_j = j + sj, ty + ddy, left_j - 1
            else:
                i, j, tx, ty = i + si, j + sj, tx + ddx, ty + ddy
                left_i, left_j = left_i - 1, left_j - 1
            cells.append((i, j))
        return cells

    def disk(self, x, y, radius):
        """Cells lying entirely inside the closed disk. Conservative by design."""
        s, (ox, oy) = self.size, self.origin
        cells = []
        for j in range(math.floor((y - radius - oy) / s), math.floor((y + radius - oy) / s) + 1):
            y0 = oy + j * s
            dy = max(abs(y0 - y), abs(y0 + s - y))
            if dy > radius:
                continue
            w = math.sqrt(radius * radius - dy * dy)
            first = math.ceil((x - w - ox) / s)
            last = math.floor((x + w - ox) / s) - 1
            cells.extend((i, j) for i in range(first, last + 1))
        return cells


DEFAULT_GRID = Grid()


def _grid(record):
    _need(type(record) is dict and set(record) == {"cell_size", "origin"})
    _need(type(record["origin"]) is list)
    return Grid(record["cell_size"], record["origin"])


# Session scan ----------------------------------------------------------------


def _cell():
    return dict(t=False, p=False, o=set(), d=0, g=False, r=False)


def _scope():
    return dict(cells={}, potential=set())


def scan_session(rows, *, grid=DEFAULT_GRID, rules=RULES):
    """Evidence of ONE decoded session. Returns (scopes, paths).

    scopes maps (map_id, plane) to {"cells": {(i, j): evidence}, "potential": statuses}.
    paths maps the same keys to polylines of connected self samples. Paths are
    for the private local view only and never enter a summary.
    """
    try:
        return _scan(rows, grid, rules)
    except (KeyError, TypeError, AttributeError, IndexError, ValueError, OverflowError):
        raise ValueError("Invalid world session") from None


def _scan(rows, grid, rules):
    scopes, paths = {}, {}
    span = None
    previous = None         # Last self sample of the open span.
    after_gap = False       # The previous span ended with an unexplained break.
    stamped = set()
    reach = {}              # Potential cells per scope, merged into evidence at the end.
    max_radius = rules["max_potential_radius_cells"] * grid.size

    def evidence(key, cell):
        scope = scopes.get(key)
        if scope is None:
            scope = scopes[key] = _scope()
        ev = scope["cells"].get(cell)
        if ev is None:
            ev = scope["cells"][cell] = _cell()
        return ev

    for row in rows:
        kind = row.get("row")
        if kind == "span":
            _need(span is None, "Invalid world session")
            span, previous = row, None
            continue
        if kind == "break":
            _need(span is not None and row["reason"] in BREAKS, "Invalid world session")
            if previous is not None and row["reason"] in GAP_BREAKS:
                evidence(previous["key"], previous["cell"])["g"] = True
            after_gap = row["reason"] in GAP_BREAKS
            span = previous = None
            continue
        _need(kind is None and span is not None and row["span"] == span["span"], "Invalid world session")
        map_id = span["map_id"]
        risky = any(v is True for v in row.get("risks", {}).values())
        found = None
        for track in row["tracks"]:
            state = track["state"]
            x, y, plane = state["x"], state["y"], state.get("plane")
            if not (_finite(x) and _finite(y)):
                continue
            key = (map_id, plane if _uint(plane) else None)
            cell = grid.cell(x, y)
            if track["kind"] != "self":
                ev = evidence(key, cell)
                ev["o"].add(track["kind"])
                ev["r"] = ev["r"] or risky
                continue
            found = dict(id=track["id"], key=key, cell=cell, x=x, y=y, t=row["t_ms"])
        if found is None:
            previous = None
            continue
        key, cell = found["key"], found["cell"]
        ev = evidence(key, cell)
        ev["t"] = True
        ev["r"] = ev["r"] or risky
        if after_gap:
            ev["g"] = True
            after_gap = False
        compass = span["capabilities"]["compass"]
        radius, status = compass["radius"], compass["status"]
        scope = scopes[key]
        if radius is None or status not in COMPASS_STATUS or not 0 < radius <= max_radius:
            scope["potential"].add("unknown")
        else:
            scope["potential"].add(status)
            stamp = (key, found["x"], found["y"], radius)
            if stamp not in stamped:
                stamped.add(stamp)
                reach.setdefault(key, set()).update(grid.disk(found["x"], found["y"], radius))
        lines = paths.setdefault(key, [])
        point = [found["x"], found["y"]]
        if previous is not None and previous["id"] == found["id"] and previous["key"] == key and key[1] is not None:
            dt = found["t"] - previous["t"]
            distance = math.hypot(found["x"] - previous["x"], found["y"] - previous["y"])
            if (0 < dt <= rules["max_step_intervals"] * span["interval_ms"]
                    and distance * 1000 <= rules["max_speed"] * dt):
                for c in grid.segment((previous["x"], previous["y"]), (found["x"], found["y"])):
                    evidence(key, c)["t"] = True
                evidence(key, previous["cell"])["d"] += dt
                lines[-1].append(point)
            else:
                # Teleport, implausible speed or long silence: never draw a corridor.
                evidence(key, previous["cell"])["g"] = True
                ev["g"] = True
                lines.append([point])
        else:
            lines.append([point])
        previous = found
    for key, cells in reach.items():
        for cell in cells:
            evidence(key, cell)["p"] = True
    return scopes, paths


def contribution(manifest_bytes, record, rows, *, grid=DEFAULT_GRID, rules=RULES):
    """One session as a contribution. The reference is the manifest digest."""
    _need(record.get("status") in STATUSES, "Invalid world session")
    scopes, paths = scan_session(rows, grid=grid, rules=rules)
    return dict(digest=digest(manifest_bytes), status=record["status"], scopes=scopes), paths


# Summary -----------------------------------------------------------------------


def _reasons(key, rec, verified, rules):
    reasons = set()
    if key[0] is None:
        reasons.add("map_unknown")
    if key[1] is None:
        reasons.add("plane_unknown")
    traversed = rec.get("traversed", [])
    dwell = sum(ms for _, ms in rec.get("dwell_ms", []))
    if traversed and dwell < rules["low_dwell_ms"]:
        reasons.add("low_dwell")
    if rec.get("gap"):
        reasons.add("gap")
    if rec.get("source_risk"):
        reasons.add("source_risk")
    potential = rec.get("potential", [])
    if potential and not traversed and not rec.get("observed") and not set(potential) & verified:
        reasons.add("range_unverified")
    if len(traversed) >= rules["confirmations"] and dwell >= rules["low_dwell_ms"]:
        reasons -= set(_CLEARABLE)
    return sorted(reasons, key=REASONS.index)


def _counts(key, cells, potential, rules):
    verified = set(potential.get("verified", []))
    kinds = {}
    totals = dict(cells=len(cells), traversed=0, potential=0, observed=0, needs_revisit=0, confirmed=0)
    for rec in cells:
        totals["traversed"] += bool(rec.get("traversed"))
        totals["potential"] += bool(rec.get("potential"))
        totals["observed"] += bool(rec.get("observed"))
        totals["needs_revisit"] += bool(_reasons(key, rec, verified, rules))
        totals["confirmed"] += len(rec.get("traversed", [])) >= rules["confirmations"]
        for kind in rec.get("observed", {}):
            kinds[kind] = kinds.get(kind, 0) + 1
    return dict(totals, observed_kinds=kinds)


def _same(a, b):
    def plain(c):
        return [c["digest"], c["status"], sorted(
            [list(key), sorted(scope["potential"]),
             sorted([list(cell), ev["t"], ev["p"], sorted(ev["o"]), ev["d"], ev["g"], ev["r"]]
                    for cell, ev in scope["cells"].items())]
            for key, scope in c["scopes"].items())]
    return plain(a) == plain(b)


def build_summary(contributions, *, grid=DEFAULT_GRID, rules=RULES):
    """Canonical summary of contributions. Identical digests count once."""
    unique = {}
    for item in contributions:
        _need(_hex64(item["digest"]) and item["status"] in STATUSES)
        seen = unique.get(item["digest"])
        if seen is not None:
            _need(_same(seen, item), "Conflicting duplicate contribution")
            continue
        unique[item["digest"]] = item
    order = sorted(unique)
    merged = {}
    for n, ref in enumerate(order):
        for key, scope in unique[ref]["scopes"].items():
            target = merged.setdefault(key, dict(cells={}, potential={}))
            for status in scope["potential"]:
                _need(status in POTENTIAL_STATUS)
                target["potential"].setdefault(status, set()).add(n)
            for cell, ev in scope["cells"].items():
                # Flags and dwell only qualify evidence. They are never evidence alone.
                _need((ev["t"] or ev["p"] or ev["o"]) and (ev["t"] or not ev["d"]))
                _need(type(ev["d"]) is int and ev["d"] >= 0)
                out = target["cells"].setdefault(cell, dict(traversed=set(), potential=set(), observed={},
                                                            dwell_ms={}, gap=set(), source_risk=set()))
                if ev["t"]:
                    out["traversed"].add(n)
                if ev["p"]:
                    out["potential"].add(n)
                for kind in ev["o"]:
                    _need(kind in OBSERVED_KINDS)
                    out["observed"].setdefault(kind, set()).add(n)
                if ev["d"]:
                    out["dwell_ms"][n] = ev["d"]
                if ev["g"]:
                    out["gap"].add(n)
                if ev["r"]:
                    out["source_risk"].add(n)
    scopes = []
    for key in sorted(merged, key=_sort_key):
        cells = []
        for cell in sorted(merged[key]["cells"]):
            ev = merged[key]["cells"][cell]
            rec = dict(i=cell[0], j=cell[1])
            for name in ("traversed", "potential", "gap", "source_risk"):
                if ev[name]:
                    rec[name] = sorted(ev[name])
            if ev["observed"]:
                rec["observed"] = {kind: sorted(v) for kind, v in sorted(ev["observed"].items())}
            if ev["dwell_ms"]:
                rec["dwell_ms"] = [[n, ms] for n, ms in sorted(ev["dwell_ms"].items())]
            if len(rec) > 2:
                cells.append(rec)
        potential = {status: sorted(v) for status, v in sorted(merged[key]["potential"].items())}
        if not cells:
            continue
        scopes.append(dict(map_id=key[0], plane=key[1], cells=cells, potential=potential,
                           counts=_counts(key, cells, potential, rules)))
    return dict(format=FORMAT, version=VERSION, grid=grid.record(), rules=dict(rules),
                contributions=[dict(digest=ref, status=unique[ref]["status"]) for ref in order],
                scopes=scopes)


def summary_bytes(summary):
    return canonical(summary)


def _indexes(value, count):
    _need(type(value) is list and value and all(_uint(n) and n < count for n in value))
    return value


def contributions_of(summary):
    """Split a validated summary back into per-contribution evidence."""
    refs = summary["contributions"]
    _need(type(refs) is list)
    out = []
    for ref in refs:
        _need(type(ref) is dict and set(ref) == {"digest", "status"})
        _need(_hex64(ref["digest"]) and ref["status"] in STATUSES)
        out.append(dict(digest=ref["digest"], status=ref["status"], scopes={}))
    count = len(out)
    _need(type(summary["scopes"]) is list)
    for scope in summary["scopes"]:
        _need(type(scope) is dict and set(scope) == {"map_id", "plane", "cells", "potential", "counts"})
        _need(scope["map_id"] is None or _uint(scope["map_id"], 1))
        _need(scope["plane"] is None or _uint(scope["plane"]))
        key = (scope["map_id"], scope["plane"])

        def at(n, key=key):
            return out[n]["scopes"].setdefault(key, _scope())

        _need(type(scope["potential"]) is dict and set(scope["potential"]) <= set(POTENTIAL_STATUS))
        for status, members in scope["potential"].items():
            for n in _indexes(members, count):
                at(n)["potential"].add(status)
        _need(type(scope["cells"]) is list)
        for rec in scope["cells"]:
            _need(type(rec) is dict and {"i", "j"} <= set(rec) <= _CELL_KEYS)
            _need(all(type(rec[a]) is int and abs(rec[a]) < 2**62 for a in ("i", "j")))
            cell = (rec["i"], rec["j"])

            def ev(n, cell=cell, at=at):
                return at(n)["cells"].setdefault(cell, _cell())

            for name, flag in (("traversed", "t"), ("potential", "p"), ("gap", "g"), ("source_risk", "r")):
                if name in rec:
                    for n in _indexes(rec[name], count):
                        ev(n)[flag] = True
            if "observed" in rec:
                _need(type(rec["observed"]) is dict and rec["observed"])
                for kind, members in rec["observed"].items():
                    _need(kind in OBSERVED_KINDS)
                    for n in _indexes(members, count):
                        ev(n)["o"].add(kind)
            if "dwell_ms" in rec:
                _need(type(rec["dwell_ms"]) is list and rec["dwell_ms"])
                for pair in rec["dwell_ms"]:
                    _need(type(pair) is list and len(pair) == 2 and _uint(pair[1], 1))
                    _indexes([pair[0]], count)
                    ev(pair[0])["d"] = pair[1]
    return out


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        _need(key not in result)
        result[key] = value
    return result


def load_summary(data):
    """Validate canonical summary bytes. Rejects without echoing content."""
    try:
        _need(type(data) is bytes and 0 < len(data) <= MAX_BYTES)
        summary = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_keys)
        _need(type(summary) is dict and set(summary) == {"format", "version", "grid", "rules",
                                                         "contributions", "scopes"})
        _need(summary["format"] == FORMAT and type(summary["version"]) is int and summary["version"] == VERSION)
        _need(canonical(summary["rules"]) == canonical(RULES))
        grid = _grid(summary["grid"])
        rebuilt = build_summary(contributions_of(summary), grid=grid, rules=RULES)
        _need(canonical(rebuilt) == data)
        return rebuilt
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, OverflowError,
            UnicodeDecodeError):
        raise ValueError("Invalid coverage summary") from None


def _validated(summary):
    return load_summary(summary if type(summary) is bytes else canonical(summary))


def merge(summaries):
    """Offline merge. Duplicate digests count once; distinct runs stay distinct."""
    parsed = [_validated(s) for s in summaries]
    if not parsed:
        return build_summary([])
    grid = parsed[0]["grid"]
    _need(all(canonical(p["grid"]) == canonical(grid) for p in parsed), "Incompatible coverage grids")
    return build_summary([c for p in parsed for c in contributions_of(p)], grid=_grid(grid))


def withdraw(summary, digests):
    """Remove contributions and recompute every aggregate. Absent digests are a no-op."""
    parsed = _validated(summary)
    drop = set(digests)
    _need(all(_hex64(d) for d in drop))
    return build_summary([c for c in contributions_of(parsed) if c["digest"] not in drop],
                         grid=_grid(parsed["grid"]))


# Reachable mask -------------------------------------------------------------------


def _get(item, name):
    return item[name] if isinstance(item, dict) else getattr(item, name)


def reachable_cells(planes, *, grid=DEFAULT_GRID, limit=MAX_MASK_CELLS):
    """Rasterize pathing trapezoids per zplane. Planes are never merged.

    Each plane is a dict or object with ``zplane`` and ``trapezoids``; each
    trapezoid has XTL, XTR, YT, XBL, XBR, YB (corners (XBL,YB), (XBR,YB),
    (XTR,YT), (XTL,YT)). A cell is reachable when it overlaps a trapezoid
    with positive area, which keeps the denominator conservative.
    """
    try:
        return _rasterize(planes, grid, limit)
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
        raise ValueError("Invalid pathing") from None


def _rasterize(planes, grid, limit):
    s, (ox, oy) = grid.size, grid.origin
    masks, total = {}, 0
    for plane in planes:
        z = _get(plane, "zplane")
        _need(_uint(z) and z not in masks, "Invalid pathing")
        cells = set()
        for trap in _get(plane, "trapezoids"):
            xtl, xtr, yt, xbl, xbr, yb = (_get(trap, k) for k in ("XTL", "XTR", "YT", "XBL", "XBR", "YB"))
            _need(all(map(_finite, (xtl, xtr, yt, xbl, xbr, yb))), "Invalid pathing")
            if yt < yb:
                xtl, xtr, yt, xbl, xbr, yb = xbl, xbr, yb, xtl, xtr, yt
            if yt == yb:
                continue
            height = yt - yb
            for j in range(math.floor((yb - oy) / s), math.ceil((yt - oy) / s)):
                low, high = max(yb, oy + j * s), min(yt, oy + (j + 1) * s)
                if high <= low:
                    continue
                xs = [x0 + (x1 - x0) * (y - yb) / height for y in (low, high) for x0, x1 in ((xbl, xtl), (xbr, xtr))]
                lo, hi = min(xs), max(xs)
                if hi <= lo:
                    continue
                cells.update((i, j) for i in range(math.floor((lo - ox) / s), math.ceil((hi - ox) / s)))
                _need(total + len(cells) <= limit, "Invalid pathing")
        total += len(cells)
        masks[z] = frozenset(cells)
    return masks


def pathing_masks(maps, *, grid=DEFAULT_GRID):
    """{map_id: {"plane_map": {agent_plane: zplane}, "masks": {zplane: cells}}}.

    plane_map is the explicit, reviewed relation between agent ``plane`` values
    and pathing ``zplane`` values. It is unverified in game: nothing is assumed
    when it is absent.
    """
    result = {}
    try:
        for entry in maps:
            map_id = _get(entry, "map_id")
            _need(_uint(map_id, 1) and map_id not in result, "Invalid pathing")
            plane_map = {}
            for pair in _get(entry, "plane_map"):
                agent, z = pair
                _need(_uint(agent) and _uint(z) and agent not in plane_map, "Invalid pathing")
                plane_map[agent] = z
            result[map_id] = dict(plane_map=plane_map, masks=reachable_cells(_get(entry, "planes"), grid=grid))
    except (KeyError, TypeError, AttributeError, ValueError):
        raise ValueError("Invalid pathing") from None
    return result


# Derived layers ------------------------------------------------------------------


def coverage(key, traversed, potential, pathing, rules=RULES):
    """Percent only against a reachable mask of the same scope. Otherwise unknown."""
    map_id, plane = key
    if map_id is None:
        return dict(status="unknown", reason="map_unknown", percent=None)
    if plane is None:
        return dict(status="unknown", reason="plane_unknown", percent=None)
    entry = (pathing or {}).get(map_id)
    if entry is None:
        return dict(status="unknown", reason="no_reachable_mask", percent=None)
    z = entry["plane_map"].get(plane)
    if z is None or z not in entry["masks"]:
        return dict(status="unknown", reason="plane_unmapped", percent=None)
    reach = entry["masks"][z]
    if not reach:
        return dict(status="unknown", reason="empty_mask", percent=None)
    inside = len(traversed & reach)
    outside = len(traversed) - inside
    if traversed and outside > rules["mismatch_ratio"] * len(traversed):
        return dict(status="unknown", reason="plane_mismatch", percent=None, outside=outside)
    return dict(status="measured", reason=None, zplane=z, reachable=len(reach), traversed=inside,
                potential=len(potential & reach), outside=outside,
                percent=round(100 * inside / len(reach), 1))


def _qualifying(scope):
    return {(r["i"], r["j"]) for r in scope["cells"] if r.get("traversed") or r.get("observed")}


def scope_layers(summary, *, baseline=None, pathing=None):
    """Per-scope cell lists for a view. Baseline None means an empty snapshot."""
    summary = _validated(summary)
    base = {}
    if baseline is not None:
        baseline = _validated(baseline)
        _need(canonical(baseline["grid"]) == canonical(summary["grid"]), "Incompatible coverage grids")
        base = {(s["map_id"], s["plane"]): _qualifying(s) for s in baseline["scopes"]}
    result = []
    for scope in summary["scopes"]:
        key = (scope["map_id"], scope["plane"])
        verified = set(scope["potential"].get("verified", []))
        traversed, potential, observed, revisit, independent = set(), set(), {}, [], []
        for rec in scope["cells"]:
            cell = (rec["i"], rec["j"])
            if rec.get("traversed"):
                traversed.add(cell)
            if rec.get("potential"):
                potential.add(cell)
            for kind in rec.get("observed", {}):
                observed.setdefault(kind, []).append(list(cell))
            reasons = _reasons(key, rec, verified, summary["rules"])
            if reasons:
                revisit.append([*cell, reasons])
            refs = set(rec.get("traversed", [])) | set(rec.get("potential", []))
            for members in rec.get("observed", {}).values():
                refs.update(members)
            independent.append([*cell, len(refs)])
        new = sorted(_qualifying(scope) - base.get(key, set()))
        mask = None
        entry = (pathing or {}).get(key[0])
        if key[1] is not None and entry is not None and entry["plane_map"].get(key[1]) in entry["masks"]:
            mask = sorted(entry["masks"][entry["plane_map"][key[1]]])
        counts = dict(scope["counts"], new=len(new))
        result.append(dict(
            map_id=key[0], plane=key[1], counts=counts,
            potential_status=sorted(scope["potential"]),
            traversed=sorted(map(list, traversed)), potential=sorted(map(list, potential)),
            observed={k: sorted(v) for k, v in sorted(observed.items())}, needs_revisit=revisit,
            independent=independent, new=[list(c) for c in new],
            reachable=None if mask is None else [list(c) for c in mask],
            coverage=coverage(key, traversed, potential, pathing, summary["rules"])))
    return result
