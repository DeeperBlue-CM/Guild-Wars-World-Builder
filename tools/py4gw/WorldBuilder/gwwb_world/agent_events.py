"""Synthetic-only event windows, classified from C1 and corrected by C2.

No listener is started, cleared or polled. A window is a batch of already
supplied observations. Two windows may overlap and cannot be deduplicated.
"""
from math import isfinite

from .profiles import require, uint, valid_id

CAPACITY = 1000
# C2 found no producer for the legacy renewal marker 43.
PRODUCED = frozenset((*range(1, 9), *range(13, 19), *range(30, 39),
                      40, 41, 42, 50, 51, 60, 70, 80, 81))
SKILLS = frozenset((*range(1, 9), 60, 70, 80, 81))
VALUES = {16: "disabled", 38: "max_hp_notice", 40: "effect", 41: "effect", 42: "effect"}
UNITS = {17: "seconds", 18: "seconds", 30: "fraction", 31: "fraction",
         32: "signed", 33: "fraction", 34: "unverified", 35: "unverified",
         36: "unverified", 37: "unverified", 50: "amount", 51: "fraction", 80: "milliseconds"}
TARGETED = frozenset((1, 2, 13, 42))
IMPACTS = frozenset((30, 31, 32, 33))


def event_window(rows, local, *, competing_reader=False):
    """Normalize one synthetic queue. local maps transient handles to scoped PNJ references."""
    require(type(rows) is list and type(competing_reader) is bool)
    require(all(uint(k, 1) and uint(v, 1) for k, v in local.items()))
    require(len(set(local.values())) == len(local))
    events = []
    previous = 0
    unsupported = False
    for row in rows[-CAPACITY:]:
        require(type(row) is dict)
        t_ms, code = row.get("t_ms"), row.get("code")
        require(uint(t_ms, previous) and uint(code, 1))
        previous = t_ms
        if code not in PRODUCED:
            unsupported = True
            continue
        agent = local.get(valid_id(row.get("agent")))
        other = local.get(valid_id(row.get("target")))
        if code in IMPACTS:
            actor, recipient = other, agent
        elif code in TARGETED:
            actor, recipient = agent, other
        elif code in (6, 17, 40, 41, 60):
            actor, recipient = None, agent
        else:
            actor, recipient = agent, None
        if actor is None and recipient is None:
            continue
        kind = "skill" if code in SKILLS else VALUES.get(code)
        value = row.get("value") if kind else None
        if value is not None:
            require(uint(value))
            if kind in ("skill", "effect"):
                value = valid_id(value)
            if code == 16:
                require(value in (0, 1))
        unit = UNITS.get(code)
        magnitude = row.get("magnitude") if unit else None
        if magnitude is not None:
            require((type(magnitude) is int and -(2**63) <= magnitude < 2**63)
                    or (type(magnitude) is float and isfinite(magnitude)))
            if code == 32:
                require(magnitude <= 0)
            if code == 33:
                require(magnitude > 0)
        events.append(dict(t_ms=t_ms, code=code, actor=actor, recipient=recipient, kind=kind,
                           value=value, unit=unit, magnitude=magnitude))
    # Neither a short window nor the number of filtered rows proves absence of loss.
    return dict(events=events, possibly_full=len(rows) >= CAPACITY, unsupported=unsupported,
                competing_reader=competing_reader, source_losses=None, source_sequence=None)
