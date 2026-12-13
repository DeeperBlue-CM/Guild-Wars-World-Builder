"""SYN-SOURCE-E-v1. Deterministic observations for the offline recorder only."""
from copy import deepcopy

from .agent_events import CAPACITY, event_window
from .dialogue_evidence import Interactions, quest_state
from .profiles import ProfileBook, require, uint
from .provider import Synthetic

_PERIOD = 15_000
# Synthetic handles are transient. Only ProfileBook's local references leave capture().
_A, _B, _C = 72100, 72101, 72102


def _action(t_ms, code, agent, target=None, *, value=None, magnitude=None):
    return dict(t_ms=t_ms, code=code, agent=agent, target=target, value=value,
                magnitude=magnitude)


# This scripted sequence supplies observations, not causal links between them.
_ACTIONS = (
    _action(0, 1, _A, _B, value=25),
    _action(100, 18, _A, magnitude=1.5),
    _action(300, 70, _A, value=25),
    _action(600, 51, _A, magnitude=0.25),
    _action(1300, 60, _B, value=25),
    _action(1500, 4, _A, value=25),
    _action(1500, 30, _B, _A, magnitude=-0.1),
    _action(1500, 30, _B, _A, magnitude=-0.1),
    _action(1700, 80, _A, value=25, magnitude=12000),
    _action(2000, 42, _A, _B, value=90),
    _action(2300, 40, _B, value=90),
    _action(2500, 34, _B, magnitude=0.8),
    _action(2750, 35, _A, magnitude=0.75),
    _action(3200, 13, _B, _A),
    _action(3600, 2, _B, _A, value=27),
    _action(4000, 31, _A, _B, magnitude=-0.15),
    _action(4300, 5, _B, value=27),
    _action(4700, 15, _B),
    _action(5100, 14, _B),
    _action(5600, 36, _B, magnitude=-1),
    _action(5900, 37, _A, magnitude=2),
    _action(6300, 7, _A, value=26),
    _action(6600, 32, _B, _A, magnitude=-0.05),
    _action(7000, 17, _B, magnitude=1),
    _action(7000, 16, _B, value=1),
    _action(8000, 16, _B, value=0),
    _action(8300, 41, _B, value=90),
    _action(8600, 50, _A, magnitude=10),
    _action(8900, 1, _A, _B, value=28),
    _action(9800, 6, _A, value=28),
    _action(9900, 3, _A, value=28),
    _action(10200, 2, _B, _A, value=27),
    _action(10700, 8, _B, value=27),
    _action(12000, 33, _A, _B, magnitude=0.15),
    _action(12600, 38, _A, value=1),
    _action(13700, 81, _A, value=25),
)


def _events(previous, now, local):
    # A long gap cannot allocate a list proportional to elapsed time. Only the
    # last CAPACITY observations can survive a window, even at uint64 limits.
    last = now // _PERIOD
    first = max(0, (previous + 1) // _PERIOD, last - 1 - CAPACITY // len(_ACTIONS))
    rows = []
    for cycle in range(first, last + 1):
        for action in _ACTIONS:
            instant = cycle * _PERIOD + action["t_ms"]
            if previous < instant <= now:
                rows.append(dict(action, t_ms=instant))
    return event_window(rows, local)


def _exchanges():
    log = Interactions()
    # Explicit responses, an unconfirmed gadget choice and a new conversation.
    return (
        dict(t_ms=0, **log.begin(1, 1, context=501, dialog=11, authoritative=True,
                                offered=[12, 13], inferred=[14])),
        dict(t_ms=1000, **log.sent(1, 1, 1, 12)),
        dict(t_ms=2100, **log.confirmed(1, 1, 1, 12, 15)),
        dict(t_ms=4200, **log.begin(1, 9000, gadget=True, context=502,
                                   offered=[21], inferred=[22])),
        dict(t_ms=5400, **log.sent(1, 9000, 2, 22)),
        dict(t_ms=9100, **log.begin(1, 2, context=502, dialog=31, authoritative=True,
                                   offered=[32])),
        dict(t_ms=10800, **log.sent(1, 2, 3, 32)),
        dict(t_ms=12900, **log.confirmed(1, 2, 3, 32, 33)),
    )


_EXCHANGES = _exchanges()
_QUESTS = (
    dict(t_ms=0, quest=501, state=quest_state(501, 501, False)),
    dict(t_ms=2400, quest=501, state=quest_state(501, None, True)),
    dict(t_ms=4200, quest=502, state=quest_state(502, None, None)),
    dict(t_ms=8500, quest=502, state=quest_state(502, 502, False)),
    dict(t_ms=13300, quest=502, state=quest_state(502, None, True)),
)


def _between(rows, previous, now):
    return [deepcopy(row) for row in rows if previous < row["t_ms"] <= now]


def _observations(category, now, index):
    phase = now % _PERIOD
    distance = min(phase, _PERIOD - phase) / 1000
    direction = 1 if phase < _PERIOD // 2 else -1
    common = dict(npc=True, login=0, model=7, plane=0, z=0, allegiance=3 if category == "enemy" else 1,
                  x=12.25 + distance, vx=direction, vy=0, moving=True, dead=False,
                  orientation=0 if direction == 1 else 3.141593, max_hp=200, max_energy=40)
    skill = 25 if phase < 1500 else 28 if 8900 <= phase < 9800 else None
    weapon = 12 if (now + 2000) % _PERIOD < _PERIOD // 2 else 15
    a = dict(common, native=_A, y=-7.5, name_ready=now >= 1000, weapon_signal=weapon,
             hp=0.85 if 4000 <= phase < 12000 else 1, hp_regen=0,
             energy=0.75 if 600 <= phase < 8600 else 1, energy_regen=2,
             casting=skill is not None, skill=skill, attacking=False, bleeding=False,
             conditioned=False, enchanted=phase >= 12000)
    bleeding = 1500 <= phase < 8300
    burning = 3000 <= phase < 6000
    b = dict(common, native=_B, y=-6.5, name_ready=True, weapon_signal=18,
             hp=1 if phase < 1500 else 0.8 if phase < 6600 else 0.75,
             hp_regen=-1 if bleeding else 0, energy=0.9, energy_regen=1,
             casting=False, attacking=3200 <= phase < 5100 or 10200 <= phase < 10700,
             knocked_down=7000 <= phase < 8000, bleeding=bleeding, conditioned=bleeding,
             effects_covered=2500 <= phase < 8500, burning=burning, poisoned=False)
    rows = [a, b]
    # Preserve the initial pair of co-moving enemy observations at any cadence.
    if (category != "enemy" or index >= 2) and (3000 <= now < 7000 or now >= 10000):
        rows.append(dict(common, native=_C, model=9, y=-11.5, owner=_B, name_ready=True,
                         hp=1, casting=False, attacking=False, conditioned=None))

    def read(key):
        if key == _C:
            return dict(primary=6, level=8, name_ref=48)
        return dict(primary=3, secondary=7, level=15, name_ref=45 if key == _B or a["name_ready"] else None,
                    weapon=weapon if key == _A else 18, offhand=21, chest=30, legs=31,
                    head=32, feet=33, hands=34, costume_body=35, costume_head=36)

    return rows, read


class RichSynthetic(Synthetic):
    """One instance and one category per visit. begin() restarts all evidence."""

    def begin(self):
        super().begin()
        self._book = ProfileBook()
        self._category = None
        self._captures = 0

    def capture(self, category, t_ms):
        previous = self._book.last_ms
        require(type(category) is str and category in ("npc", "enemy"))
        require(self._category in (None, category) and uint(t_ms, previous + 1))
        rows, read = _observations(category, t_ms, self._captures)
        frame = self._book.observe(t_ms, rows, read)
        self._category = category
        self._captures += 1
        frame["entities"].sort(key=lambda entity: entity["local_id"])
        frame.update(window=_events(previous, t_ms, self._book.references()),
                     interactions=_between(_EXCHANGES, previous, t_ms),
                     quests=_between(_QUESTS, previous, t_ms))
        return frame
