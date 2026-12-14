"""Reference encoder and decoder for gwwb-session v1 rows. No host dependency.

One codec per session, retained across segment boundaries. The producer
supplies full scenes. Only canonical minimal rows are written or accepted.
"""
from copy import deepcopy
import json

from .delta import different
from .profiles import require, uint
from .rich_validation import _interaction, _ordered, _window
from .world_schema import (BREAKS, KINDS, RISKS, check_capabilities, check_profile,
                           check_state, profile_fields, state_fields)

NO_RISKS = dict.fromkeys(RISKS, False)


def _same(a, b):
    """Byte equality of canonical JSON. Python's == treats 1, 1.0 and True as equal; JSON does not."""
    return (json.dumps(a, sort_keys=True, separators=(",", ":"), allow_nan=False)
            == json.dumps(b, sort_keys=True, separators=(",", ":"), allow_nan=False))


def _diff(values, old):
    return {k: v for k, v in values.items() if different(v, old[k])}


def _check_references(tracks, visible):
    for track in tracks:
        state = track["state"]
        for field in ("owner", "target"):
            value = state.get(field)
            require(value is None or (value in visible and value != track["id"]))
        require(state.get("casting_skill") is None or state.get("casting") is True)


class SessionCodec:
    """Validates every scene. Encoding and decoding share the same state machine."""

    def __init__(self):
        self.last_t = 0
        self.rows = 0
        self.highest = 0
        self.interaction_id = 0
        self.span = None          # Open span record or None.
        self.span_count = 0
        self.active = {}
        self.risks = NO_RISKS.copy()
        self.spans, self.frames, self.tracks, self.events = [], 0, 0, 0
        self._reset_span_state()

    def _reset_span_state(self):
        self.active = {}
        self.frame_t = None
        self.instance_ms = None
        self.quests = {}
        self.scope = None

    # Spans -----------------------------------------------------------------

    def open_span(self, t_ms, map_id, instance_ms, interval_ms, capabilities):
        row = dict(row="span", t_ms=t_ms, span=self.span_count + 1, map_id=map_id,
                   instance_ms=instance_ms, interval_ms=interval_ms,
                   capabilities=deepcopy(capabilities))
        self._span(row)
        return row

    def _span(self, row):
        require(type(row) is dict and set(row) == {"row", "t_ms", "span", "map_id", "instance_ms",
                                                   "interval_ms", "capabilities"})
        require(self.span is None and uint(row["t_ms"], self.last_t))
        require(uint(row["span"], 1) and row["span"] == self.span_count + 1)
        require(row["map_id"] is None or uint(row["map_id"], 1))
        require(row["instance_ms"] is None or uint(row["instance_ms"]))
        require(uint(row["interval_ms"], 1) and row["interval_ms"] <= 60_000)
        check_capabilities(row["capabilities"])
        self._reset_span_state()
        self.span = row
        self.span_count += 1
        self.instance_ms = row["instance_ms"]
        self.last_t = row["t_ms"]
        self.rows += 1
        self.spans.append(dict(span=row["span"], map_id=row["map_id"], start_ms=row["t_ms"],
                               end_ms=None, end=None))

    def close_span(self, t_ms, reason):
        row = dict(row="break", t_ms=t_ms, span=self.span_count, reason=reason)
        self._break(row)
        return row

    def _break(self, row):
        require(type(row) is dict and set(row) == {"row", "t_ms", "span", "reason"})
        require(self.span is not None and uint(row["span"], 1) and row["span"] == self.span_count)
        require(uint(row["t_ms"], self.last_t) and row["reason"] in BREAKS)
        self.span = None
        self.last_t = row["t_ms"]
        self.rows += 1
        self.spans[-1].update(end_ms=row["t_ms"], end=row["reason"])
        self._reset_span_state()

    # Frames ----------------------------------------------------------------

    def encode(self, scene):
        """scene: decoded frame without span and map_id. Returns the delta row."""
        return self._frame(scene)

    def _frame(self, scene):
        require(type(scene) is dict and set(scene) == {"t_ms", "instance_ms", "tracks", "events",
                                                       "interactions", "quests", "risks"})
        require(self.span is not None)
        now = scene["t_ms"]
        require(uint(now, self.last_t) and (self.frame_t is None or now > self.frame_t))
        instance = scene["instance_ms"]
        require(instance is None or (uint(instance) and (self.instance_ms is None or instance >= self.instance_ms)))
        kinds = set(self.span["capabilities"]["kinds"])
        tracks = scene["tracks"]
        require(type(tracks) is list)
        new, changes, current, previous_id, selves = [], [], {}, 0, 0
        for track in tracks:
            require(type(track) is dict and set(track) == {"id", "kind", "model", "revision",
                                                           "checked_ms", "profile", "state"})
            key, kind = track["id"], track["kind"]
            require(uint(key, previous_id + 1) and type(kind) is str and kind in KINDS and kind in kinds)
            previous_id = key
            selves += kind == "self"
            require(track["model"] is None or uint(track["model"], 1))
            check_profile(kind, track["profile"])
            check_state(kind, track["state"])
            old = self.active.get(key)
            if old is None:
                require(key > self.highest and track["revision"] == 1 and track["checked_ms"] == now)
                new.append(dict(id=key, kind=kind, model=track["model"],
                                profile=dict(track["profile"]), state=dict(track["state"])))
            else:
                require(old["kind"] == kind and old["model"] == track["model"])
                row = dict(id=key)
                if track["revision"] == old["revision"] + 1:
                    require(track["checked_ms"] == now)
                    row["profile"] = _diff(track["profile"], old["profile"])
                    require(row["profile"])
                else:
                    require(track["revision"] == old["revision"])
                    require(not _diff(track["profile"], old["profile"]))
                    require(track["checked_ms"] in (old["checked_ms"], now))
                    if track["checked_ms"] != old["checked_ms"]:
                        row["check"] = True
                state = _diff(track["state"], old["state"])
                if state:
                    row["state"] = state
                if len(row) > 1:
                    changes.append(row)
            current[key] = dict(kind=kind, model=track["model"], revision=track["revision"],
                                checked_ms=track["checked_ms"], profile=dict(track["profile"]),
                                state=dict(track["state"]))
        require(selves <= 1)
        _check_references(tracks, set(current))
        left = sorted(self.active.keys() - current.keys())
        valid = self.active.keys() | current.keys()

        risks = scene["risks"]
        require(type(risks) is dict and set(risks) == set(RISKS) and all(type(v) is bool for v in risks.values()))
        events = scene["events"]
        lower = (self.frame_t if self.frame_t is not None else self.span["t_ms"] - 1)
        _window(dict(events=events, possibly_full=risks["possibly_full"], unsupported=risks["unsupported"],
                     competing_reader=risks["competing_reader"], source_sequence=None, source_losses=None),
                lower, now)
        for event in events:
            for name in ("actor", "recipient"):
                require(event[name] is None or event[name] in valid)

        interactions = scene["interactions"]
        scope, latest = self.scope, self.interaction_id
        for event in _ordered(interactions, lower, now):
            _interaction(event)
            i = event["interaction"]
            if "subject" in event:
                require(i > latest and (event["gadget"] or event["subject"] in valid))
                scope, latest = (i, tuple(event["offered"]), None), i
            else:
                require(scope and i == scope[0])
                if "sent" in event:
                    require(scope[2] is None and event["offered_natively"] == (event["sent"] in scope[1]))
                    scope = (i, scope[1], event["sent"])
                else:
                    require(event["for_choice"] == scope[2])
                    scope = None
        quests, states = scene["quests"], self.quests.copy()
        for row in _ordered(quests, lower, now):
            require(type(row) is dict and set(row) == {"t_ms", "quest", "state"})
            require(uint(row["quest"], 1) and row["state"] in ("unknown", "active", "completed"))
            require(states.get(row["quest"]) != row["state"])
            states[row["quest"]] = row["state"]

        result = dict(row="frame", t_ms=now, span=self.span_count)
        if instance is not None:
            result["instance_ms"] = instance
        risk_changes = _diff(risks, self.risks)
        for key, value in (("new", new), ("changes", changes), ("left", left),
                           ("events", deepcopy(events)), ("interactions", deepcopy(interactions)),
                           ("quests", deepcopy(quests)), ("risks", risk_changes)):
            if value:
                result[key] = value
        # Commit only after every check passed.
        self.active, self.frame_t, self.last_t = current, now, now
        if instance is not None:
            self.instance_ms = instance
        self.highest = max([self.highest, *current])
        self.scope, self.interaction_id, self.quests = scope, latest, states
        self.risks = dict(risks)
        self.rows += 1
        self.frames += 1
        self.tracks += len(new)
        self.events += len(events)
        return result

    # Decoding ----------------------------------------------------------------

    def decode(self, row):
        """Return the decoded scene for a frame, or the row itself for span and break."""
        try:
            require(type(row) is dict and row.get("row") in ("span", "frame", "break"))
            if row["row"] == "span":
                self._span(deepcopy(row))
                return row
            if row["row"] == "break":
                self._break(dict(row))
                return row
            return self._expand(row)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError):
            raise ValueError("Invalid world session row") from None

    def _expand(self, row):
        allowed = {"row", "t_ms", "span", "instance_ms", "new", "changes", "left", "events",
                   "interactions", "quests", "risks"}
        require(set(row) <= allowed and self.span is not None and uint(row["span"], 1)
                and row["span"] == self.span_count)
        now = row["t_ms"]
        require(uint(now))
        left = row.get("left", [])
        require(type(left) is list and all(uint(k, 1) and k in self.active for k in left))
        tracks = {}
        for item in row.get("new", []):
            require(type(item) is dict and set(item) == {"id", "kind", "model", "profile", "state"})
            require(uint(item["id"], 1) and item["id"] not in tracks and item["kind"] in KINDS)
            tracks[item["id"]] = dict(id=item["id"], kind=item["kind"], model=item["model"], revision=1,
                                      checked_ms=now, profile=item["profile"], state=item["state"])
        edits = {}
        for change in row.get("changes", []):
            require(type(change) is dict and set(change) <= {"id", "state", "profile", "check"})
            require(uint(change["id"], 1) and change["id"] in self.active and change["id"] not in edits)
            require("check" not in change or change["check"] is True)
            edits[change["id"]] = change
        for key, old in self.active.items():
            if key in left:
                require(key not in edits)
                continue
            change = edits.get(key, {})
            kind = old["kind"]
            profile, revision, checked = old["profile"], old["revision"], old["checked_ms"]
            if "profile" in change:
                patch = change["profile"]
                require(type(patch) is dict and set(patch) <= set(profile_fields(kind)))
                profile, revision, checked = profile | patch, revision + 1, now
            elif "check" in change:
                checked = now
            patch = change.get("state", {})
            require(type(patch) is dict and set(patch) <= set(state_fields(kind)))
            check_state(kind, patch, partial=True)
            tracks[key] = dict(id=key, kind=kind, model=old["model"], revision=revision,
                               checked_ms=checked, profile=dict(profile), state=old["state"] | patch)
        risks = self.risks | row.get("risks", {})
        scene = dict(t_ms=now, instance_ms=row.get("instance_ms"),
                     tracks=[tracks[k] for k in sorted(tracks)], events=row.get("events", []),
                     interactions=row.get("interactions", []), quests=row.get("quests", []),
                     risks=risks)
        # Only the canonical minimal delta is accepted.
        require(_same(self._frame(deepcopy(scene)), row))
        return dict(scene, span=self.span_count, map_id=self.span["map_id"], left=left)

    # Summary ---------------------------------------------------------------

    def summary(self):
        return dict(spans=deepcopy(self.spans), frames=self.frames, tracks=self.tracks, events=self.events)

