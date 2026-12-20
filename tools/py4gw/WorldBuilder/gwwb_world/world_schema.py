"""Closed field sets of the gwwb-session v1 format. No host dependency.

The Rust kit mirrors these tables. Changing them requires a new format version.
"""
from .profiles import FLAGS, INDIRECT, METRICS, PROFILE, _number, require, uint

FORMAT = "gwwb-session"
VERSION = 1
PRODUCER = "gwwb-world/1"
SOURCES = ("synthetic", "py4gw-reforged")

LIVING = ("self", "ally", "neutral", "enemy", "spirit_pet", "minion", "npc_minipet")
OBJECTS = ("gadget", "item")
KINDS = LIVING + OBJECTS
ALLEGIANCE_KIND = {1: "ally", 2: "neutral", 3: "enemy", 4: "spirit_pet", 5: "minion", 6: "npc_minipet"}
ROLES = ("hero", "henchman", "mercenary", "companion", "party")
BREAKS = ("stop", "map_change", "loading", "instance_reset", "gap", "clock", "source_error")
RISKS = ("array_full", "competing_reader", "possibly_full", "unsupported")
EVENT_MODES = ("off", "peek", "cooperative")
COMPASS_STATUS = ("declared", "verified")
SKILL_SLOTS = 8


class IncompleteSample(Exception):
    """Raised by a source whose read is known to be incomplete, for example when
    the host lists no controlled character while a map is ready. The recorder
    writes nothing for that sample, keeps the span and track identity, and
    retries shortly. A long run of them ends the span as a gap."""

LIVING_PROFILE = PROFILE + ("role",)
SELF_PROFILE = LIVING_PROFILE + ("skillbar", "attributes")
LIVING_STATE = METRICS + FLAGS + INDIRECT + ("plane", "owner", "allegiance", "casting_skill")
SELF_STATE = LIVING_STATE + ("target", "recharge", "adrenaline")
OBJECT_STATE = ("x", "y", "z", "plane")


def profile_fields(kind):
    if kind == "self":
        return SELF_PROFILE
    return LIVING_PROFILE if kind in LIVING else ()


def state_fields(kind):
    if kind == "self":
        return SELF_STATE
    return LIVING_STATE if kind in LIVING else OBJECT_STATE


def ref(value):
    return value is None or uint(value, 1)


def _slots(value, check):
    return value is None or (type(value) is list and len(value) == SKILL_SLOTS
                             and all(v is None or check(v) for v in value))


def _attributes(value):
    if value is None:
        return True
    if type(value) is not list:
        return False
    previous = -1  # Attribute 0 exists (Fast Casting).
    for row in value:
        if not (type(row) is list and len(row) == 3 and uint(row[0]) and row[0] > previous
                and all(v is None or uint(v) for v in row[1:])):
            return False
        previous = row[0]
    return True


def check_profile(kind, profile):
    require(type(profile) is dict and set(profile) == set(profile_fields(kind)))
    for key, value in profile.items():
        if key == "role":
            require(value is None or (type(value) is str and value in ROLES))
        elif key == "skillbar":
            require(_slots(value, lambda v: uint(v, 1)))
        elif key == "attributes":
            require(_attributes(value))
        else:
            require(ref(value))


def check_state(kind, state, partial=False):
    """Type checks only. References are resolved by the stream validator."""
    fields = state_fields(kind)
    require(type(state) is dict and (set(state) <= set(fields) if partial else set(state) == set(fields)))
    for key, value in state.items():
        if key in ("x", "y"):
            require(_number(value) is not None)
        elif key in METRICS or key == "z":
            require(value is None or _number(value) is not None)
        elif key in FLAGS:
            require(value is None or type(value) is bool)
        elif key in INDIRECT:
            require(value is None or value is True)
        elif key in ("plane",):
            require(value is None or uint(value))
        elif key in ("owner", "allegiance", "casting_skill", "target"):
            require(ref(value))
        elif key == "recharge":
            require(_slots(value, uint))
        elif key == "adrenaline":
            require(_slots(value, lambda v: _number(v) is not None))
        else:
            require(False)


def check_capabilities(caps):
    require(type(caps) is dict and set(caps) == {"compass", "events", "kinds", "party_roles"})
    compass = caps["compass"]
    require(type(compass) is dict and set(compass) == {"radius", "status"})
    radius, status = compass["radius"], compass["status"]
    if radius is None:
        require(status is None)
    else:
        require(type(radius) is float and 0 < radius < 1e6 and status in COMPASS_STATUS)
    require(caps["events"] in EVENT_MODES and type(caps["party_roles"]) is bool)
    kinds = caps["kinds"]
    require(type(kinds) is list and kinds == sorted(set(kinds)) and all(k in KINDS for k in kinds))
