"""Lossless changes for one visit. All state is scoped to the session."""
from math import copysign

from .profiles import PROFILE, METRICS, FLAGS, INDIRECT, require, uint
from .reforged_conditions import CONDITION_SKILLS
from .rich_validation import validate_frame

STATE = METRICS + FLAGS + INDIRECT + ("plane", "owner", "allegiance", "casting_skill")
RISKS = ("possibly_full", "unsupported", "competing_reader")
EMPTY_PROFILE = dict.fromkeys(PROFILE)
EMPTY_STATE = dict.fromkeys(STATE)


def different(a, b):
    # JSON integers, floating point and booleans are distinct observations.
    return (type(a) is not type(b) or a != b or
            (type(a) is float and a == 0 and copysign(1, a) != copysign(1, b)))


def diff(values, old):
    return {k: v for k, v in values.items() if different(v, old[k])}


def _patch(old, changes):
    require(type(changes) is dict and changes.keys() <= old.keys())
    require(all(different(value, old[k]) for k, value in changes.items()))
    return old | changes


def positions(frame, quests):
    return dict(t_ms=frame["t_ms"], observations=[
        dict(local_id=e["local_id"], model_id=e["model"], dialogue_ref=None,
             **{k: e["state"][k] for k in ("x", "y", "z", "plane")})
        for e in frame["entities"]],
        quests=[dict(id=k, state=v) for k, v in sorted(quests.items())] or None, dialogue=None)


class Delta:
    """One encoder OR decoder per visit, retained across segment boundaries."""

    def __init__(self, source="synthetic"):
        require(source in ("synthetic", "py4gw-reforged"))
        self.source = source
        self.last = -1
        self.highest = self.interaction_id = 0
        self.active = {}
        self.risks = dict.fromkeys(RISKS, False)
        self.quests = {}
        self.interaction = None

    def _advance(self, frame):
        now = frame["t_ms"]
        validate_frame(frame, self.last)
        if self.source == "py4gw-reforged":
            # Opening an interaction never attests a choice.
            for row in frame["interactions"]:
                require("subject" in row and row["instance"] == 1 and not row["gadget"]
                        and (row["context"] is not None or row["dialogue"] is not None))
        current, changes, highest = {}, [], self.highest
        for item in frame["entities"]:
            key, change = item["local_id"], item["change"]
            old = self.active.get(key)
            row = dict(local_id=key)
            if old is None:
                require(key > highest and change is not None)
                highest = key
                row["model"] = item["model"]
            else:
                require(old["model"] is not None and old["model"] == item["model"])
            require(item["revision"] == (old["revision"] if old else 0) + int(change is not None))
            checked = old["checked_ms"] if old else None
            profile = old["profile"] if old else EMPTY_PROFILE
            if change is not None:
                require(change["previous_check_ms"] == checked and item["checked_ms"] == now)
                row["profile"] = diff(change["values"], profile)
                require(not old or row["profile"])
                profile = change["values"].copy()
            elif item["checked_ms"] != checked:
                require(item["checked_ms"] == now)
                row["check"] = True
            state = item["state"]
            changed = diff(state, old["state"] if old else EMPTY_STATE)
            if self.source == "py4gw-reforged":
                # Only a positive skill observation is meaningful. Losing
                # coverage returns to unknown, never to a negative finding.
                for field in INDIRECT:
                    if field in changed and changed[field] is not None:
                        require(changed[field] is True)
                        changed[field] = CONDITION_SKILLS[field]
            if changed:
                row["state"] = changed
            if len(row) > 1:
                changes.append(row)
            current[key] = dict(model=item["model"], state=state.copy(), profile=profile,
                                revision=item["revision"], checked_ms=item["checked_ms"])
        require(list(current) == sorted(current))
        valid = self.active.keys() | current.keys()
        window = frame["window"]
        for event in window["events"]:
            for name in ("actor", "recipient"):
                require(event[name] is None or event[name] in valid)
        scope, latest = self.interaction, self.interaction_id
        for event in frame["interactions"]:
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
        quests = self.quests.copy()
        for q in frame["quests"]:
            require(quests.get(q["quest"]) != q["state"])
            quests[q["quest"]] = q["state"]
        risks = {k: window[k] for k in RISKS}
        result = dict(t_ms=now)
        for k, v in (("left", sorted(self.active.keys() - current.keys())), ("changes", changes),
                     ("risks", diff(risks, self.risks)), ("events", window["events"]),
                     ("interactions", frame["interactions"]), ("quests", frame["quests"])):
            if v:
                result[k] = v
        self.active, self.highest, self.last = current, highest, now
        self.risks, self.quests = risks, quests
        self.interaction, self.interaction_id = scope, latest
        return result

    def encode(self, frame):
        return self._advance(frame)

    def decode(self, row):
        try:
            return self._expand(row)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError):
            raise ValueError("Invalid rich visit delta") from None

    def _expand(self, row):
        require(type(row) is dict and uint(row["t_ms"], self.last + 1))
        now = row["t_ms"]
        left = row.get("left", [])
        require(type(left) is list and all(uint(k, 1) and k in self.active for k in left))
        edits = {}
        for change in row.get("changes", []):
            require(type(change) is dict and uint(change["local_id"], 1))
            require("check" not in change or change["check"] is True)
            edits[change["local_id"]] = change
        entities = []
        for key in sorted((self.active.keys() - set(left)) | edits.keys()):
            old, change = self.active.get(key), edits.get(key, {})
            profile, checked = None, old["checked_ms"] if old else None
            if "profile" in change:
                values = _patch(old["profile"] if old else EMPTY_PROFILE, change["profile"])
                profile = dict(previous_check_ms=checked, values=values)
            updates = change.get("state", {})
            if self.source == "py4gw-reforged" and updates:
                require(type(updates) is dict)
                updates = updates.copy()
                for field in INDIRECT:
                    if field in updates and updates[field] is not None:
                        require(uint(updates[field]) and updates[field] == CONDITION_SKILLS[field])
                        updates[field] = True
            state = _patch(old["state"] if old else EMPTY_STATE, updates)
            entities.append(dict(local_id=key, model=old["model"] if old else change["model"],
                                 revision=(old["revision"] if old else 0) + int(profile is not None),
                                 checked_ms=now if profile or "check" in change else checked,
                                 change=profile, state=state))
        window = dict(_patch(self.risks, row.get("risks", {})), events=row.get("events", []),
                      source_losses=None, source_sequence=None)
        frame = dict(t_ms=now, entities=entities, window=window,
                     interactions=row.get("interactions", []), quests=row.get("quests", []))
        # Only the canonical minimal delta is accepted. A failed read terminates
        # this stream, including if the caller is salvaging an intact prefix.
        require(self._advance(frame) == row)
        return frame
