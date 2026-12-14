"""Episodes and decision windows from validated world sessions.

Inputs, evidence and outcomes are kept apart:

- an observation holds only information available at the decision time, each
  field with its age and an explicit missingness reason;
- action evidence holds what was observed inside the window, tagged with an
  evidence stage (observed_event, state_change, inferred). Nothing is a command:
  user input is never recorded by the source;
- outcome evidence and later action evidence are referenced by id from the
  window's `future` section and never copied into the observation.
"""
from hashlib import sha256
import json
import math
from pathlib import Path

from . import DatasetError
from . import reader
from . import runs as runlib

DEFAULT_SALT = "SYN-RUN-01-public-salt"

EVENT_TYPES = {
    1: "skill_activated", 2: "attack_skill_activated", 3: "skill_stopped", 4: "skill_finished",
    5: "attack_skill_finished", 6: "interrupted", 7: "instant_skill_activated", 8: "attack_skill_stopped",
    13: "attack_started", 14: "attack_stopped", 15: "melee_attack_finished", 16: "disabled",
    17: "knocked_down", 18: "cast_time", 30: "damage", 31: "critical_damage", 32: "armor_ignoring_damage",
    33: "healing", 34: "current_health", 35: "current_energy", 36: "health_regen_change",
    37: "energy_regen_change", 38: "reached_max_hp", 40: "effect_applied", 41: "effect_removed",
    42: "effect_on_target", 50: "energy_gained", 51: "energy_spent", 60: "skill_damage",
    70: "skill_activate_packet", 80: "skill_recharge", 81: "skill_recharged",
}
ACTIVATIONS = frozenset((1, 2, 7, 70))
KINDS = ("self", "ally", "neutral", "enemy", "spirit_pet", "minion", "npc_minipet", "gadget", "item")
OBJECTS = ("gadget", "item")
STAGES = ("observed_event", "state_change", "inferred")

# Feature definition. Any change here changes the digest recorded in the manifest.
FEATURES = {
    "version": "gwwb-d1-features/1",
    "decision_time": "time of the earlier frame of the window; inputs use rows available at or before it",
    "freshness": "carry fields reuse the last non-null value of the same track in the same span "
                 "when its age is at most freshness_factor * span interval_ms; otherwise missing=stale",
    "freshness_factor": 3,
    "missing_reasons": ["unobserved", "stale", "null_at_source", "not_applicable"],
    "self_carry": ["x", "y", "hp", "max_hp", "energy", "max_energy", "moving", "attacking", "casting",
                   "knocked_down", "dead"],
    "self_instant": ["target", "casting_skill", "recharge"],
    "self_profile": ["primary", "secondary", "level", "skillbar"],
    "target_carry": ["x", "y", "hp", "casting", "dead"],
    "target_instant": ["casting_skill"],
    "nearby_living": ["hp", "dead", "casting"],
    "recent_events": {"max": 8, "horizon_ms": 5000},
    "action_fields": ["moving", "attacking", "casting", "casting_skill", "target", "knocked_down", "dead"],
    "followup_ms": 2000,
    "window_breaks": ["span_break", "self_missing", "self_identity_change", "target_identity_ambiguous",
                      "late_frame"],
    "inferred_rules": ["possible_skill_start: casting rose without an observed activation event of the "
                       "same skill by the same actor in the window"],
}


def features_digest():
    raw = json.dumps(FEATURES, sort_keys=True, separators=(",", ":")).encode()
    return sha256(raw).hexdigest()


def _key(prefix, *parts):
    return prefix + sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:10]


def _r(value):
    return None if value is None else round(value, 3)


# Sources ---------------------------------------------------------------------

def load_sources(paths, *, allow_partial=False):
    """Read and validate every manifest. Any defect, such as a missing segment, fails the build."""
    loaded, seen = [], set()
    for position, path in enumerate(paths, 1):
        path = Path(path)
        try:
            data = path.read_bytes()
            record, rows = reader.load_session(path, allow_partial=allow_partial)
        except (OSError, ValueError):
            raise DatasetError(f"Input {position} failed session validation") from None
        digest = sha256(data).hexdigest()
        if digest in seen:
            raise DatasetError(f"Input {position} duplicates another input")
        seen.add(digest)
        loaded.append(dict(digest=digest, record=record, rows=rows))
    loaded.sort(key=lambda s: s["digest"])
    for index, source in enumerate(loaded, 1):
        source["key"] = f"S{index}"
    return loaded


# Observation helpers --------------------------------------------------------

class _History:
    """Last non-null value and time per track and field, inside one span."""

    def __init__(self):
        self.values = {}

    def update(self, frame):
        t = frame["t_ms"]
        for track in frame["tracks"]:
            slot = self.values.setdefault(track["id"], {})
            for field, value in track["state"].items():
                if value is not None:
                    slot[field] = (value, t)

    def carry(self, track, field, t0, fresh):
        value = track["state"].get(field)
        if value is not None:
            return dict(value=value, age_ms=0, missing=None)
        last = self.values.get(track["id"], {}).get(field)
        if last is None:
            return dict(value=None, age_ms=None, missing="unobserved")
        age = t0 - last[1]
        if age <= fresh:
            return dict(value=last[0], age_ms=age, missing=None)
        return dict(value=None, age_ms=age, missing="stale")


def _instant(value, applicable=True):
    if not applicable:
        return dict(value=None, age_ms=None, missing="not_applicable")
    if value is None:
        return dict(value=None, age_ms=None, missing="null_at_source")
    return dict(value=value, age_ms=0, missing=None)


def _relative(a, b):
    """Difference of two field objects, with the larger age. Missing if either is missing."""
    if a["missing"] or b["missing"]:
        return dict(value=None, age_ms=None, missing=a["missing"] or b["missing"])
    return dict(value=_r(b["value"] - a["value"]), age_ms=max(a["age_ms"], b["age_ms"]), missing=None)


def _channel(span_row, frame):
    if span_row["capabilities"]["events"] == "off":
        return "off"
    risks = frame["risks"]
    if risks["competing_reader"] or risks["possibly_full"] or risks["unsupported"]:
        return "degraded"
    return "observed"


def _scene(frame):
    return json.dumps(dict(tracks=frame["tracks"], events=frame["events"], quests=frame["quests"],
                           interactions=frame["interactions"], risks=frame["risks"], left=frame["left"]),
                      sort_keys=True, separators=(",", ":"))


# Episode --------------------------------------------------------------------

class _Episode:
    def __init__(self, source, run, route, salt, span_rows, all_frames):
        self.source, self.run, self.route, self.span_rows = source, run, route, span_rows
        self.all_frames = all_frames
        self.channels = []
        self.key = _key("R", salt, source["digest"], route["route"], run.start_ms)
        self.windows, self.observations, self.evidence, self.outcomes = [], [], [], []
        self.breaks, self.ambiguities = [], []
        self.tracks = {}

    def _eid(self):
        return f"{self.key}-E{len(self.evidence) + 1:04d}"

    # Evidence -------------------------------------------------------------

    def _event_evidence(self, frame, window, start_ms, self_id, channel):
        for order, event in enumerate(frame["events"]):
            self.evidence.append(dict(
                evidence=self._eid(), run=self.key, window=window, stage="observed_event", is_command=False,
                type=EVENT_TYPES.get(event["code"], "unnamed"), code=event["code"],
                subject=event["actor"], recipient=event["recipient"], field=None,
                value=event["value"], value_kind=event["kind"], magnitude=event["magnitude"], unit=event["unit"],
                before=None, after=None,
                t_ms=event["t_ms"], available_ms=frame["t_ms"], interval=[start_ms, frame["t_ms"]], order=order,
                span=frame["span"], involves_self=self_id is not None and self_id in (event["actor"], event["recipient"]),
                source="event_queue", channel=channel, basis=[],
                uncertainty="source_time; queue completeness not proven"))

    def _state_evidence(self, f0, f1, me0, me1, window):
        made = {}
        a, b = me0["state"], me1["state"]
        for field in FEATURES["action_fields"]:
            if a.get(field) != b.get(field):
                after = b.get(field)
                record = dict(
                    evidence=self._eid(), run=self.key, window=window, stage="state_change", is_command=False,
                    type="state_change", code=None, subject=me1["id"], recipient=None, field=field,
                    value=None, value_kind=None, magnitude=None, unit=None, before=a.get(field), after=after,
                    t_ms=None, available_ms=f1["t_ms"], interval=[f0["t_ms"], f1["t_ms"]], order=None,
                    span=f1["span"], involves_self=True, source="state_delta", channel=None, basis=[],
                    uncertainty="value_became_unknown" if after is None and field not in ("target", "casting_skill")
                    else "changed between samples; exact time and input unknown")
                self.evidence.append(record)
                made[field] = record
        positions = [a.get("x"), a.get("y"), b.get("x"), b.get("y")]
        if None not in positions and (positions[0], positions[1]) != (positions[2], positions[3]):
            self.evidence.append(dict(
                evidence=self._eid(), run=self.key, window=window, stage="state_change", is_command=False,
                type="state_change", code=None, subject=me1["id"], recipient=None, field="position",
                value=None, value_kind=None, magnitude=_r(math.hypot(positions[2] - positions[0],
                                                                    positions[3] - positions[1])),
                unit="game_units", before=[positions[0], positions[1]], after=[positions[2], positions[3]],
                t_ms=None, available_ms=f1["t_ms"], interval=[f0["t_ms"], f1["t_ms"]], order=None,
                span=f1["span"], involves_self=True, source="state_delta", channel=None, basis=[],
                uncertainty="sampled positions; path between samples unknown"))
        return made

    def _inferred(self, f0, f1, me1, window, changes):
        cast = changes.get("casting")
        if cast is None or cast["after"] is not True:
            return
        skill = me1["state"].get("casting_skill")
        observed = any(e["code"] in ACTIVATIONS and e["actor"] == me1["id"]
                       and (skill is None or e["value"] == skill) for e in f1["events"])
        if observed:
            return
        basis = [cast["evidence"]] + ([changes["casting_skill"]["evidence"]] if "casting_skill" in changes else [])
        self.evidence.append(dict(
            evidence=self._eid(), run=self.key, window=window, stage="inferred", is_command=False,
            type="possible_skill_start", code=None, subject=me1["id"], recipient=None, field=None,
            value=skill, value_kind="skill" if skill is not None else None, magnitude=None, unit=None,
            before=None, after=None, t_ms=None, available_ms=f1["t_ms"], interval=[f0["t_ms"], f1["t_ms"]],
            order=None, span=f1["span"], involves_self=True, source="rule.possible_skill_start",
            channel=None, basis=basis,
            uncertainty="inferred from a state change; no activation event observed; input unobserved"))

    # Observation ------------------------------------------------------------

    def _observation(self, window, frame, history, fresh, span_row, recent, span_start):
        t0 = frame["t_ms"]
        me = runlib.self_track(frame)
        state = me["state"]
        fields = {f: history.carry(me, f, t0, fresh) for f in FEATURES["self_carry"]}
        casting = fields["casting"]["value"]
        fields["casting_skill"] = _instant(state.get("casting_skill"), applicable=casting is not False)
        fields["target"] = _instant(state.get("target"))
        fields["recharge"] = _instant(state.get("recharge"))
        profile_age = t0 - me["checked_ms"]
        profile = {f: (dict(value=me["profile"].get(f), age_ms=profile_age, missing=None)
                       if me["profile"].get(f) is not None else
                       dict(value=None, age_ms=profile_age, missing="null_at_source"))
                   for f in FEATURES["self_profile"]}
        by_id = {t["id"]: t for t in frame["tracks"]}
        target = None
        target_id = state.get("target")
        if target_id is not None and target_id in by_id:
            other = by_id[target_id]
            tf = {f: history.carry(other, f, t0, fresh) for f in FEATURES["target_carry"]}
            tf["casting_skill"] = _instant(other["state"].get("casting_skill"),
                                           applicable=tf["casting"]["value"] is not False)
            dx, dy = _relative(fields["x"], tf["x"]), _relative(fields["y"], tf["y"])
            if dx["missing"] or dy["missing"]:
                distance = dict(value=None, age_ms=None, missing=dx["missing"] or dy["missing"])
            else:
                distance = dict(value=_r(math.hypot(dx["value"], dy["value"])),
                                age_ms=max(dx["age_ms"], dy["age_ms"]), missing=None)
            target = dict(track=target_id, kind=other["kind"], model=other["model"], fields=tf, distance=distance)
        nearby = []
        for other in frame["tracks"]:
            if other["id"] == me["id"]:
                continue
            item = dict(track=other["id"], kind=other["kind"], model=other["model"],
                        role=None if other["kind"] in OBJECTS else other["profile"].get("role"),
                        dx=_relative(fields["x"], history.carry(other, "x", t0, fresh)),
                        dy=_relative(fields["y"], history.carry(other, "y", t0, fresh)))
            if other["kind"] not in OBJECTS:
                item["fields"] = {f: history.carry(other, f, t0, fresh) for f in FEATURES["nearby_living"]}
            else:
                item["fields"] = {}
            nearby.append(item)
        horizon, limit = FEATURES["recent_events"]["horizon_ms"], FEATURES["recent_events"]["max"]
        past = [r for r in recent if r[0] <= t0 and t0 - r[1]["t_ms"] <= horizon][-limit:]
        complete = all(c == "observed" for t, c in self.channels if t0 - horizon <= t <= t0)
        events = []
        for available, event, order in past:
            role = ("self" if event["actor"] == me["id"] else "target" if event["actor"] == target_id
                    and target_id is not None else "other" if event["actor"] is not None else None)
            events.append(dict(code=event["code"], type=EVENT_TYPES.get(event["code"], "unnamed"),
                               actor=event["actor"], recipient=event["recipient"], actor_role=role,
                               value=event["value"], magnitude=event["magnitude"], unit=event["unit"],
                               age_ms=t0 - event["t_ms"], available_age_ms=t0 - available, order=order))
        objective = None
        for item in self.run.events:
            if item["type"] == "objective_state" and item["available_ms"] <= t0:
                objective = item
        reached = [dict(checkpoint=e["checkpoint"], age_ms=t0 - e["t_ms"]) for e in self.run.events
                   if e["type"] == "checkpoint_reached" and e["t_ms"] <= t0]
        caps = span_row["capabilities"]
        context = dict(
            map_id=frame["map_id"], span=frame["span"], run_ms=t0 - self.run.start_ms, span_ms=t0 - span_start,
            objective=(dict(value=objective["state"], age_ms=t0 - objective["t_ms"], missing=None) if objective
                       else dict(value=None, age_ms=None, missing="unobserved")),
            checkpoints_reached=reached, event_channel=_channel(span_row, frame), recent_events_complete=complete,
            kinds_not_attempted=sorted(set(KINDS) - set(caps["kinds"])),
            compass=caps["compass"]["status"], risks={k: v for k, v in sorted(frame["risks"].items())})
        return dict(window=window, run=self.key, decision_ms=t0, freshness_ms=fresh,
                    self=dict(track=me["id"], fields=fields, profile=profile),
                    target=target if target is not None else dict(track=None, missing="null_at_source"),
                    nearby=nearby, context=context, recent_events=events)

    # Build ------------------------------------------------------------------

    def build(self):
        for part in self.run.spans:
            span_row = self.span_rows[part["span"]]
            fresh = FEATURES["freshness_factor"] * span_row["interval_ms"]
            history, recent = _History(), []
            # History may use rows of the span that precede the run start: they were available.
            prior = [f for f in self.all_frames[part["span"]] if f["t_ms"] < part["frames"][0]["t_ms"]]
            for frame in prior:
                history.update(frame)
                for order, event in enumerate(frame["events"]):
                    recent.append((frame["t_ms"], event, order))
                self.channels.append((frame["t_ms"], _channel(span_row, frame)))
            previous, chain = None, 0
            for frame in part["frames"]:
                self._track_frame(frame)
                channel = _channel(span_row, frame)
                me1 = runlib.self_track(frame)
                window, reason = None, None
                if previous is None:
                    reason = "span_start"
                else:
                    me0 = runlib.self_track(previous)
                    reason = self._break_reason(previous, frame, me0, me1, fresh)
                if reason is None:
                    window = f"{self.key}-W{len(self.windows) + 1:04d}"
                    observation = self._observation(window, previous, history, fresh, span_row, recent,
                                                    span_row["t_ms"])
                elif previous is not None:
                    self.breaks.append(dict(source=self.source["key"], run=self.key, span=frame["span"],
                                            at_ms=frame["t_ms"], reason=reason))
                start_ms = previous["t_ms"] if previous is not None else span_row["t_ms"]
                first = len(self.evidence)
                self._event_evidence(frame, window, start_ms, me1["id"] if me1 else None, channel)
                if window is not None:
                    changes = self._state_evidence(previous, frame, me0, me1, window)
                    self._inferred(previous, frame, me1, window, changes)
                    ids = [e["evidence"] for e in self.evidence[first:]]
                    counts = {s: sum(e["stage"] == s for e in self.evidence[first:]) for s in STAGES}
                    repeated = _scene(previous) == _scene(frame)
                    self.windows.append(dict(
                        window=window, run=self.key, source=self.source["key"], span=frame["span"], chain=chain,
                        start_ms=previous["t_ms"], end_ms=frame["t_ms"], decision_ms=previous["t_ms"],
                        run_ms=previous["t_ms"] - self.run.start_ms, event_channel=channel,
                        evidence=ids, evidence_counts=counts,
                        empty_interval=None if ids else ("nothing_observed" if channel == "observed"
                                                         else "channel_unavailable"),
                        repeated_observation=repeated, commands="not_recorded",
                        observation=window, future=None, split=None))
                    self.observations.append(observation)
                else:
                    chain += 1
                history.update(frame)
                for order, event in enumerate(frame["events"]):
                    recent.append((frame["t_ms"], event, order))
                self.channels.append((frame["t_ms"], channel))
                previous = frame
        self._outcomes()
        self._future()

    def _break_reason(self, f0, f1, me0, me1, fresh):
        if me0 is None or me1 is None:
            return "self_missing"
        if me0["id"] != me1["id"]:
            return "self_identity_change"
        if f1["t_ms"] - f0["t_ms"] > fresh:
            return "late_frame"
        before = {u["id"] for u in f0["tracks"]}
        new = [t for t in f1["tracks"] if t["id"] not in before]
        gone = {t["id"]: t for t in f0["tracks"] if t["id"] in f1["left"]}
        ambiguous = False
        for old in gone.values():
            for candidate in new:
                if old["kind"] == candidate["kind"] and old["model"] is not None \
                        and old["model"] == candidate["model"]:
                    involves = ("self" if old["kind"] == "self" else
                                "target" if me0["state"].get("target") == old["id"] else "other")
                    self.ambiguities.append(dict(source=self.source["key"], run=self.key, span=f1["span"],
                                                 t_ms=f1["t_ms"], left=old["id"], new=candidate["id"],
                                                 kind=old["kind"], model=old["model"], involves=involves))
                    ambiguous = ambiguous or involves in ("self", "target")
        return "target_identity_ambiguous" if ambiguous else None

    def _track_frame(self, frame):
        for track in frame["tracks"]:
            item = self.tracks.get(track["id"])
            if item is None:
                item = self.tracks[track["id"]] = dict(
                    track=track["id"], run=self.key, source=self.source["key"], span=frame["span"],
                    kind=track["kind"], model=track["model"],
                    role=None if track["kind"] in ("gadget", "item") else track["profile"].get("role"),
                    first_ms=frame["t_ms"], last_ms=frame["t_ms"], frames=0, revisions=track["revision"],
                    first_is_spawn=False, end=None, ambiguous_with=[])
            item["last_ms"] = frame["t_ms"]
            item["frames"] += 1
            item["revisions"] = track["revision"]
        for key in frame["left"]:
            if key in self.tracks:
                self.tracks[key]["end"] = "left_observation"

    def _outcomes(self):
        for event in self.run.events:
            record = dict(outcome=f"{self.key}-O{len(self.outcomes) + 1:03d}", run=self.key, **event)
            record.setdefault("available_ms", event["t_ms"])
            self.outcomes.append(record)
        self.outcomes.append(dict(outcome=f"{self.key}-O{len(self.outcomes) + 1:03d}", run=self.key,
                                  type="run_outcome", t_ms=self.run.termination["t_ms"],
                                  available_ms=self.run.termination["t_ms"], outcome_label=self.run.outcome,
                                  supporting=[o["outcome"] for o in self.outcomes
                                         if o["type"] in ("objective_state", "termination", "self_dead")]))
        for item in self.ambiguities:
            if item["new"] in self.tracks:
                self.tracks[item["new"]]["ambiguous_with"].append(item["left"])
            if item["left"] in self.tracks:
                self.tracks[item["left"]]["ambiguous_with"].append(item["new"])
        for track in self.tracks.values():
            if track["end"] is None:
                track["end"] = "span_or_run_end"

    def _future(self):
        follow = FEATURES["followup_ms"]
        final = self.outcomes[-1]["outcome"]
        for window in self.windows:
            end = window["end_ms"]
            evidence = [e["evidence"] for e in self.evidence
                        if e["involves_self"] and e["window"] != window["window"]
                        and end < e["available_ms"] <= end + follow]
            outcomes = [o["outcome"] for o in self.outcomes[:-1]
                        if window["start_ms"] < o["available_ms"] <= end + follow and o["type"] != "run_start"]
            window["future"] = dict(evidence=evidence, outcomes=outcomes + [final])


# Dataset --------------------------------------------------------------------

def extract(paths, *, routes=None, salt=DEFAULT_SALT, allow_partial=False):
    """Validated sources in, record lists out. Deterministic for the same inputs and salt."""
    routes = [runlib.check_route(r) for r in (routes or [runlib.SYN_ROUTE_01])]
    names = [r["route"] for r in routes]
    if len(set(names)) != len(names):
        raise DatasetError("Duplicate route identifiers")
    claimed = [m for r in routes for m in r["route_maps"]]
    if len(set(claimed)) != len(claimed):
        raise DatasetError("Route maps overlap")
    if type(salt) is not str or not salt:
        raise DatasetError("Invalid salt")
    sources = load_sources(paths, allow_partial=allow_partial)
    episodes, spans_out = [], []
    for source in sources:
        spans = runlib.split_spans(source["rows"])
        span_rows = {s["span"]["span"]: s["span"] for s in spans}
        all_frames = {s["span"]["span"]: s["frames"] for s in spans}
        source["spans"] = spans
        used = {}
        for route in routes:
            for run in runlib.detect_runs(source["rows"], route):
                episode = _Episode(source, run, route, salt, span_rows, all_frames)
                episode.build()
                episodes.append(episode)
                for part in run.spans:
                    used[part["span"]] = episode.key
        for span in spans:
            head, end = span["span"], span["end"]
            if head["span"] not in used:
                continue
            caps = head["capabilities"]
            spans_out.append(dict(
                source=source["key"], span=head["span"], run=used[head["span"]], map_id=head["map_id"],
                start_ms=head["t_ms"], end_ms=end["t_ms"] if end else None, end=end["reason"] if end else None,
                interval_ms=head["interval_ms"], frames=len(span["frames"]),
                events=sum(len(f["events"]) for f in span["frames"]),
                instance_clock="present" if head["instance_ms"] is not None else "absent",
                time_origin="session_start", time_unit="ms", coordinate_units="game_units",
                clock_uncertainty="sample times from the recorder clock; event times from the source",
                capabilities=dict(events=caps["events"], kinds=caps["kinds"], party_roles=caps["party_roles"],
                                  compass_status=caps["compass"]["status"],
                                  compass_radius=caps["compass"]["radius"])))
    episodes.sort(key=lambda e: (e.source["key"], e.run.start_ms, e.route["route"]))
    return dict(sources=sources, routes=routes, episodes=episodes, spans=spans_out, salt=salt)


def run_record(episode):
    run, source = episode.run, episode.source
    first = run.spans[0]["frames"][0]
    party = {}
    for track in first["tracks"]:
        if track["kind"] == "ally":
            role = track["profile"].get("role") or "unknown"
            party[role] = party.get(role, 0) + 1
    caps = [episode.span_rows[s["span"]]["capabilities"] for s in run.spans]
    route = episode.route
    windows = episode.windows
    return dict(
        run=episode.key, source=source["key"], route=route["route"], group=route["group"],
        activity=route["activity"], fictional=route["fictional"], ordinal=run.ordinal,
        build_version=None, difficulty=None, party_at_start=dict(sorted(party.items())),
        start_ms=run.start_ms, end_ms=run.end_ms, duration_ms=run.end_ms - run.start_ms,
        start_evidence=run.start_evidence, start_criteria=dict(start_maps=route["start_maps"]),
        end_criteria=dict(objective_quest=route["objective_quest"], exit_maps=route["exit_maps"],
                          route_maps=route["route_maps"], max_transition_ms=route["max_transition_ms"]),
        termination=run.termination, outcome=run.outcome, complete=run.complete,
        spans=[s["span"] for s in run.spans], maps=[s["map_id"] for s in run.spans],
        checkpoints_reached=[e["checkpoint"] for e in run.events if e["type"] == "checkpoint_reached"],
        checkpoints_missed=[p["checkpoint"] for p in route["checkpoints"] if p["checkpoint"] not in run.reached],
        discontinuities=run.discontinuities, source_status=source["record"]["status"],
        collection_scope=dict(events=sorted({c["events"] for c in caps}),
                              kinds=sorted({k for c in caps for k in c["kinds"]})),
        patterns=dict(
            interruptions=sum(1 for e in episode.evidence if e["type"] == "interrupted" and e["involves_self"]),
            stationary_windows=sum(1 for w in windows if not any(
                e["field"] == "position" for e in episode.evidence if e["window"] == w["window"])),
            deaths=sum(1 for e in run.events if e["type"] == "self_dead"),
            recoveries=sum(1 for e in run.events if e["type"] == "self_recovered")),
        windows=len(windows), split=None)
