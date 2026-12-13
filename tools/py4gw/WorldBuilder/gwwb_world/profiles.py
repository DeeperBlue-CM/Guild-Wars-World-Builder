"""Synthetic-only presence profiles. No game bindings or visit format dependencies."""
from copy import deepcopy
import math


def require(ok):
    if not ok:
        raise ValueError("Invalid synthetic evidence")


def uint(n, minimum=0):
    return type(n) is int and minimum <= n < 2**64


def valid_id(n):
    return n if uint(n, 1) else None


PROFILE = ("name_ref", "primary", "secondary", "level", "weapon", "offhand", "chest",
           "legs", "head", "feet", "hands", "costume_body", "costume_head")
METRICS = ("x", "y", "z", "orientation", "vx", "vy", "hp", "max_hp", "hp_regen",
           "energy", "max_energy", "energy_regen")
FLAGS = ("bleeding", "crippled", "poisoned", "deep_wound", "conditioned", "enchanted",
         "hexed", "weapon_spell", "knocked_down", "moving", "attacking", "casting", "dead")
INDIRECT = ("burning", "blindness", "cracked_armor", "dazed", "disease", "weakness")


def _number(value):
    if type(value) is int and -(2**63) <= value < 2**63:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    return None


def _flag(value):
    return value if type(value) is bool else None


def _profile(raw):
    # Only catalog references. No strings, item handles, or user-supplied names.
    result = {k: valid_id(raw.get(k)) for k in PROFILE}
    if raw.get("ambiguous") is True:
        result["name_ref"] = None
    return result


def _state(row, local):
    state = {k: _number(row.get(k)) for k in METRICS}
    state.update({k: _flag(row.get(k)) for k in FLAGS})
    for key in INDIRECT:
        state[key] = _flag(row.get(key)) if row.get("effects_covered") is True else None
    plane = row.get("plane")
    state.update(plane=plane if uint(plane) else None,
                 owner=local.get(valid_id(row.get("owner"))),
                 allegiance=valid_id(row.get("allegiance")),
                 casting_skill=valid_id(row.get("skill")) if state["casting"] is True else None)
    return state


class ProfileBook:
    """One book per synthetic instance. Call observe with a full visible set, [] on gaps."""

    def __init__(self, recheck_ms=30_000):
        require(uint(recheck_ms, 1))
        self.recheck_ms = recheck_ms
        self.last_ms = -1
        self._active = {}
        self._next_id = 1

    def references(self):
        """Temporary resolver for the current batch. Never serialize this mapping."""
        return {key: value["local_id"] for key, value in self._active.items()}

    def coverage(self, labels=None):
        """Count known fields on current tracks, including cached revisions."""
        named = resolved = main = other = 0
        oldest = self.last_ms
        for track in self._active.values():
            profile = track["profile"]
            ref = profile["name_ref"]
            named += ref is not None
            if labels is not None and ref is not None:
                resolved += bool(labels.get(ref))
            main += profile["weapon"] is not None
            other += profile["offhand"] is not None
            oldest = min(oldest, track["checked_ms"])
        return dict(total=len(self._active), named=named, resolved=resolved if labels is not None else None,
                    main=main, other=other, age_ms=self.last_ms - oldest if self._active else None)

    def observe(self, t_ms, rows, read_profile):
        require(uint(t_ms) and t_ms > self.last_ms)
        current, entries, next_id = {}, [], self._next_id
        valid = {}
        for row in rows:
            require(type(row) is dict)
            key = valid_id(row.get("native"))
            if key is None:
                continue
            require(key not in valid)
            valid[key] = row
        for key in sorted(valid):
            row = valid[key]
            if not (row.get("npc") is True and uint(row.get("login")) and row["login"] == 0):
                continue
            model = valid_id(row.get("model"))
            track = self._active.get(key)
            if track is None or track["model"] != model or model is None:
                track = dict(local_id=next_id, model=model, checked_ms=None, revision=0)
                next_id += 1
            current[key] = track.copy()

        local = {key: track["local_id"] for key, track in current.items()}
        for key, track in current.items():
            row = valid[key]
            signal = (valid_id(row.get("weapon_signal")), valid_id(row.get("allegiance")),
                      _flag(row.get("name_ready")))
            checked = track["checked_ms"]
            revision = None
            if (checked is None or t_ms - checked >= self.recheck_ms or signal != track["signal"]
                    or (signal[-1] is True and track["profile"]["name_ref"] is None
                        and t_ms - checked >= 1000)):
                raw = read_profile(key)
                require(type(raw) is dict)
                profile = _profile(raw)
                if track.get("profile") != profile:
                    track["revision"] += 1
                    track["profile"] = profile
                    revision = dict(previous_check_ms=checked, values=profile.copy())
                track.update(checked_ms=t_ms, signal=signal)
            entries.append(dict(local_id=track["local_id"], model=track["model"],
                                revision=track["revision"], checked_ms=track["checked_ms"],
                                change=revision, state=_state(row, local)))

        # Publish only a complete frame. A failed sample must be retried or followed by a gap.
        self._active = current
        self._next_id, self.last_ms = next_id, t_ms
        return dict(t_ms=t_ms, entities=entries)


def replay_frames(frames, t_ms):
    """Reduce trusted outputs of ProfileBook up to the requested point, including gaps."""
    require(uint(t_ms))
    active, previous, highest = {}, -1, 0
    for frame in frames:
        now = frame["t_ms"]
        require(uint(now) and now > previous)
        if now > t_ms:
            break
        previous = now
        current = {}
        for item in frame["entities"]:
            key, change = item["local_id"], item["change"]
            require(uint(key, 1) and key not in current)
            old = active.get(key)
            if old is None:
                require(key > highest and change is not None)
                highest = key
            else:
                require(old["model"] == item["model"])
            require(item["revision"] == (old["revision"] if old else 0) + int(change is not None))
            if change is not None:
                require(change["previous_check_ms"] == (old["checked_ms"] if old else None))
                require(item["checked_ms"] == now)
                profile = change["values"]
            else:
                require(item["checked_ms"] in (old["checked_ms"], now))
                profile = old["profile"]
            current[key] = dict(local_id=key, model=item["model"], revision=item["revision"],
                                checked_ms=item["checked_ms"], profile=profile, state=item["state"])
        active = current
    return dict(observed_ms=None if previous < 0 else previous,
                entities=deepcopy(list(active.values())))
