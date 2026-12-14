"""Run definitions, run detection and outcome rules. Pure functions over decoded session rows.

A run is one attempt at a route. It starts on a start map, may continue across
documented breaks onto other route maps and ends on observable evidence only:

- success: the objective quest was observed `completed`;
- failure: the last observed local-character state in the route was `dead` and
  the attempt then left the route (an exit map or another map was observed);
- abandoned: an exit map was observed after the route while the objective was
  not observed completed and the character was not observed dead;
- unknown: anything else, in particular a trace that simply ends (stop, gap
  without resumption, partial end). A trace end is never a success.
"""
from copy import deepcopy
from hashlib import sha256
import json
import math

from . import DatasetError

OUTCOMES = ("success", "failure", "abandoned", "unknown")
# Breaks across which an attempt may continue when the next span is on a route map.
CONTINUE_BREAKS = ("loading", "map_change", "gap", "source_error")
DISCONTINUITIES = ("gap", "source_error")

# SYN-ROUTE-01. Entirely fictional: map numbers, regions and the quest are invented.
SYN_ROUTE_01 = {
    "route": "SYN-ROUTE-01",
    "group": "SYN-ROUTE-01",
    "activity": "synthetic_route",
    "fictional": True,
    "start_maps": [41],
    "route_maps": [41, 42],
    "exit_maps": [30],
    "max_transition_ms": 10000,
    "objective_quest": 7001,
    "checkpoints": [
        {"checkpoint": "CP1", "map_id": 41, "x": 800.0, "y": 0.0, "radius": 150.0},
        {"checkpoint": "CP2", "map_id": 41, "x": 1500.0, "y": 0.0, "radius": 150.0},
        {"checkpoint": "CP3", "map_id": 42, "x": 0.0, "y": 800.0, "radius": 150.0},
    ],
}

_ROUTE_KEYS = {"route", "group", "activity", "fictional", "start_maps", "route_maps", "exit_maps",
               "max_transition_ms", "objective_quest", "checkpoints"}


def _uint(value, minimum=0):
    return type(value) is int and minimum <= value < 2**63


def _ident(value):
    return (type(value) is str and 0 < len(value) <= 40
            and all(c.isascii() and (c.isalnum() or c in "-_.") for c in value))


def check_route(route):
    """Validate a route definition and return a normalized deep copy."""
    ok = type(route) is dict and set(route) == _ROUTE_KEYS
    if ok:
        ok = (_ident(route["route"]) and _ident(route["group"]) and _ident(route["activity"])
              and type(route["fictional"]) is bool
              and _uint(route["max_transition_ms"], 1) and _uint(route["objective_quest"], 1))
        for key in ("start_maps", "route_maps", "exit_maps"):
            ok = ok and type(route[key]) is list and all(_uint(m, 1) for m in route[key])
        ok = ok and route["start_maps"] and set(route["start_maps"]) <= set(route["route_maps"])
        ok = ok and not set(route["exit_maps"]) & set(route["route_maps"])
        points = route["checkpoints"]
        ok = ok and type(points) is list
        names = set()
        for point in points if ok else ():
            ok = ok and type(point) is dict and set(point) == {"checkpoint", "map_id", "x", "y", "radius"}
            ok = ok and _ident(point["checkpoint"]) and point["checkpoint"] not in names
            ok = ok and point["map_id"] in route["route_maps"]
            ok = ok and all(type(point[k]) is float and math.isfinite(point[k]) for k in ("x", "y", "radius"))
            ok = ok and point["radius"] > 0
            if ok:
                names.add(point["checkpoint"])
    if not ok:
        raise DatasetError("Invalid route definition")
    result = deepcopy(route)
    for key in ("start_maps", "route_maps", "exit_maps"):
        result[key] = sorted(set(result[key]))
    return result


def route_digest(route):
    raw = json.dumps(route, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return sha256(raw).hexdigest()


def split_spans(rows):
    """Group decoded rows into spans: dict(span=row, frames=[...], end=break row or None)."""
    spans, current, last_t = [], None, -1
    try:
        for row in rows:
            kind = row.get("row") if "row" in row else "frame"
            if row["t_ms"] < last_t:
                raise DatasetError("Rows out of order")
            last_t = row["t_ms"]
            if kind == "span":
                if current is not None and current["end"] is None:
                    raise DatasetError("Span opened inside a span")
                current = dict(span=row, frames=[], end=None)
                spans.append(current)
            elif kind == "break":
                if current is None or current["end"] is not None:
                    raise DatasetError("Break outside a span")
                current["end"] = row
            else:
                if current is None or current["end"] is not None or row["span"] != current["span"]["span"]:
                    raise DatasetError("Frame outside its span")
                current["frames"].append(row)
    except (KeyError, TypeError, AttributeError):
        raise DatasetError("Malformed decoded rows") from None
    return spans


def self_track(frame):
    selves = [t for t in frame["tracks"] if t["kind"] == "self"]
    return selves[0] if selves else None


def _inside(track, point, map_id):
    if track is None or point["map_id"] != map_id:
        return False
    x, y = track["state"].get("x"), track["state"].get("y")
    if x is None or y is None:
        return False
    return math.hypot(x - point["x"], y - point["y"]) <= point["radius"]


class _Run:
    def __init__(self, ordinal, span, frame, entry):
        self.ordinal = ordinal
        self.start_ms = frame["t_ms"]
        self.end_ms = frame["t_ms"]
        self.start_evidence = entry
        self.spans = []           # dict(span=number, map_id, frames=[frame...])
        self.events = []          # Observable outcome evidence in time order.
        self.reached = set()
        self.objective = None
        self.last_dead = None
        self.success = None
        self.termination = None
        self.discontinuities = []
        self.add_span(span)
        self.events.append(dict(type="run_start", t_ms=frame["t_ms"], span=span["span"]["span"],
                                start_evidence=entry))

    def add_span(self, span):
        self.spans.append(dict(span=span["span"]["span"], map_id=span["span"]["map_id"],
                               interval_ms=span["span"]["interval_ms"], frames=[]))


def _observe(run, frame, route):
    """Feed one frame to an open run. Returns True when the frame completes the run."""
    run.spans[-1]["frames"].append(frame)
    run.end_ms = frame["t_ms"]
    me = self_track(frame)
    span, map_id = frame["span"], frame["map_id"]
    for quest in frame["quests"]:
        if quest["quest"] == route["objective_quest"]:
            run.objective = quest["state"]
            run.events.append(dict(type="objective_state", t_ms=quest["t_ms"], available_ms=frame["t_ms"],
                                   span=span, quest=quest["quest"], state=quest["state"]))
            if quest["state"] == "completed" and run.success is None:
                run.success = dict(t_ms=quest["t_ms"], available_ms=frame["t_ms"], span=span)
    for point in route["checkpoints"]:
        if point["checkpoint"] not in run.reached and _inside(me, point, map_id):
            run.reached.add(point["checkpoint"])
            run.events.append(dict(type="checkpoint_reached", t_ms=frame["t_ms"], span=span,
                                   checkpoint=point["checkpoint"], basis="self_position"))
    if me is not None:
        dead = me["state"].get("dead")
        if dead is not None:
            if dead is True and run.last_dead is not True:
                run.events.append(dict(type="self_dead", t_ms=frame["t_ms"], span=span, basis="dead_flag"))
            elif dead is False and run.last_dead is True:
                run.events.append(dict(type="self_recovered", t_ms=frame["t_ms"], span=span, basis="dead_flag"))
            run.last_dead = dead
    return run.success is not None


def _terminate(run, reason, t_ms, **extra):
    run.termination = dict(reason=reason, t_ms=t_ms, **extra)
    run.events.append(dict(type="termination", t_ms=t_ms, reason=reason, **extra))


def decide_outcome(run):
    """Outcome from observable evidence only. See the module docstring."""
    reason = run.termination["reason"] if run.termination else None
    if run.success is not None:
        return "success"
    left_route = reason in ("exit_map", "left_route")
    if left_route and run.last_dead is True:
        return "failure"
    if reason == "exit_map":
        return "abandoned"
    return "unknown"


def detect_runs(rows, route):
    """Runs of one session for one route, in time order. rows: decoded rows from the reader."""
    spans = split_spans(rows)
    runs, current = [], None
    previous = None
    for span in spans:
        head = span["span"]
        map_id = head["map_id"]
        if current is not None:
            end = previous["end"]
            reason = end["reason"] if end else None
            pause = head["t_ms"] - (end["t_ms"] if end else head["t_ms"])
            first = span["frames"][0] if span["frames"] else None
            resumable = (reason in CONTINUE_BREAKS and map_id in route["route_maps"]
                         and pause <= route["max_transition_ms"] and first is not None
                         and self_track(first) is not None)
            if resumable:
                kind = "discontinuity" if reason in DISCONTINUITIES else "map_transition"
                current.events.append(dict(type=kind, t_ms=end["t_ms"], reason=reason,
                                           from_span=previous["span"]["span"], to_span=head["span"],
                                           to_map=map_id, resumed_ms=head["t_ms"]))
                if kind == "discontinuity":
                    current.discontinuities.append(dict(reason=reason, t_ms=end["t_ms"]))
                current.add_span(span)
            else:
                if map_id in route["exit_maps"] and reason in ("loading", "map_change"):
                    _terminate(current, "exit_map", head["t_ms"], break_reason=reason, map_id=map_id)
                elif reason in ("loading", "map_change") and map_id not in route["route_maps"]:
                    _terminate(current, "left_route", head["t_ms"], break_reason=reason, map_id=map_id)
                else:
                    _terminate(current, "trace_end", end["t_ms"] if end else current.end_ms,
                               break_reason=reason)
                runs.append(current)
                current = None
        if current is None and map_id in route["start_maps"]:
            entered = previous is not None and previous["span"]["map_id"] not in route["route_maps"]
            for frame in span["frames"]:
                if self_track(frame) is not None:
                    current = _Run(len(runs) + 1, span, frame,
                                   "map_entry" if entered and frame is span["frames"][0] else "first_observation")
                    break
            if current is not None:
                frames = [f for f in span["frames"] if f["t_ms"] >= current.start_ms]
            else:
                frames = []
        elif current is not None:
            frames = span["frames"]
        else:
            frames = []
        for frame in frames:
            if _observe(current, frame, route):
                _terminate(current, "objective_completed", current.success["available_ms"])
                runs.append(current)
                current = None
                break
        previous = span
    if current is not None:
        end = previous["end"]
        _terminate(current, "trace_end", end["t_ms"] if end else current.end_ms,
                   break_reason=end["reason"] if end else None)
        runs.append(current)
    for run in runs:
        run.outcome = decide_outcome(run)
        run.complete = run.start_evidence == "map_entry" and run.outcome != "unknown"
        run.spans = [s for s in run.spans if s["frames"]]
    return runs
