"""SYN-RUN-01. Two fictional attempts on the fictional route SYN-ROUTE-01, recorded as world sessions.

Usage: python -B tools/dataset/syn_run_01.py [home]
Prints one manifest path per attempt. Output defaults to .local/syn-run-01 (gitignored).

Everything is invented: maps 30 (outpost), 41 and 42 (route), models, skills,
quest 7001, positions and timings. No game, account or recording is involved.
The sessions go through the real WorldRecorder with a fake clock. For this
fixture only, the 32-hex session identifiers are derived from a fixed label so
that regeneration is byte-identical; real sessions keep random identifiers.

Attempt A succeeds: entry, CP1, CP2, transition to map 42, CP3, objective completed.
It contains two genuine equal-time damage events (3700 ms).
Attempt B: an interrupted skill (activation 3400 ms, interruption 3650 ms, with a
distinct enemy event at the same 3650 ms), a dropped event window (competing
reader at 4500 ms, one source event lost), an ambiguous re-appearance of the
targeted enemy model (5500 ms), the map transition, a span with the event
channel off (map 42) containing a cast seen only as a state change, a hero health
value that is carried then goes stale, an energy value carried within the
freshness limit, a never-read maximum energy, a hesitation with a repeated unchanged frame
(9500 ms), then an abandoned objective: back to the outpost with quest 7001 active.
"""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import sys
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools" / "py4gw"))
sys.path.insert(0, str(HERE))
from WorldBuilder.gwwb_world import world_store  # noqa: E402
from WorldBuilder.gwwb_world.agent_events import event_window  # noqa: E402
from WorldBuilder.gwwb_world.world_book import WorldBook  # noqa: E402
from WorldBuilder.gwwb_world.world_recorder import WorldRecorder  # noqa: E402
from WorldBuilder.gwwb_world.world_schema import (KINDS, LIVING_PROFILE, LIVING_STATE,  # noqa: E402
                                                  OBJECT_STATE, SELF_PROFILE, SELF_STATE)
from gwwb_dataset.runs import SYN_ROUTE_01  # noqa: E402

FIXTURE = "SYN-RUN-01"
INTERVAL_MS = 500
OUTPOST, HOLLOW, VAULT = 30, 41, 42
QUEST = SYN_ROUTE_01["objective_quest"]
NAMES = {OUTPOST: "Synthetic Gate", HOLLOW: "Synthetic Hollow", VAULT: "Synthetic Vault"}
# (from_ms, to_ms, map or None for a loading screen)
PLANS = {
    "A": [(0, 1000, OUTPOST), (1000, 2000, None), (2000, 7000, HOLLOW), (7000, 7500, None), (7500, 10**9, VAULT)],
    "B": [(0, 1000, OUTPOST), (1000, 2000, None), (2000, 7000, HOLLOW), (7000, 7500, None), (7500, 10000, VAULT),
          (10000, 10500, None), (10500, 10**9, OUTPOST)],
}
UNTIL = {"A": 10500, "B": 11500}
# Source events by native handle. drained: lost to a competing reader before capture.
EVENTS = {
    "A": [dict(t_ms=3200, code=1, agent=11, target=13, value=11),
          dict(t_ms=3700, code=4, agent=11, target=0, value=11),
          dict(t_ms=3700, code=30, agent=13, target=11, value=11, magnitude=-0.2),
          dict(t_ms=3700, code=30, agent=13, target=11, value=11, magnitude=-0.2),
          dict(t_ms=4800, code=13, agent=11, target=13, value=0),
          dict(t_ms=4900, code=30, agent=13, target=11, value=0, magnitude=-0.6),
          dict(t_ms=8000, code=81, agent=21, target=0, value=11)],
    "B": [dict(t_ms=3400, code=1, agent=11, target=13, value=12),
          dict(t_ms=3650, code=7, agent=13, target=11, value=57),
          dict(t_ms=3650, code=6, agent=11, target=0, value=12),
          dict(t_ms=4200, code=13, agent=13, target=11, value=0, drained=True)],
}
QUESTS = {"A": [dict(t_ms=9600, quest=QUEST, state="completed")], "B": []}
DROPPED = {"A": (), "B": (4500,)}


def _overlap(t, window):
    return max(0, min(t, window[1]) - window[0]) if t > window[0] else 0


def _living(kind, **values):
    state = dict.fromkeys(SELF_STATE if kind == "self" else LIVING_STATE)
    state.update(dead=False, moving=False, attacking=False, casting=False, knocked_down=False, bleeding=False,
                 crippled=False, poisoned=False, deep_wound=False, conditioned=False, enchanted=False, hexed=False,
                 weapon_spell=False, z=0.0, plane=0, orientation=0.0)
    state.update(values)
    return state


def _profile(kind, **values):
    profile = dict.fromkeys(SELF_PROFILE if kind == "self" else LIVING_PROFILE)
    profile.update(values)
    return profile


SELF_PROFILE_VALUES = dict(level=20, primary=1, secondary=3, skillbar=[11, 12, 13, 14, 15, 16, 17, 18],
                           attributes=[[1, 12, 12], [3, 8, 9]])


def _self(native, **state):
    values = dict(max_hp=480, max_energy=30, recharge=[0] * 8, adrenaline=[0.0] * 8)
    values.update(state)
    return dict(native=native, kind="self", model=1, profile=_profile("self", **SELF_PROFILE_VALUES),
                state=_living("self", **values))


def _hero(native, **state):
    return dict(native=native, kind="ally", model=2, profile=_profile("ally", level=20, role="hero"),
                state=_living("ally", **state))


class RouteAttempt:
    """Scripted world source with the recorder's source interface. clock() returns elapsed ms."""

    source = "synthetic"

    def __init__(self, clock, attempt):
        if attempt not in PLANS:
            raise ValueError("Unknown attempt")
        self.clock = clock
        self.attempt = attempt
        self.book = WorldBook()

    def _visit(self, t):
        for start, end, map_id in PLANS[self.attempt]:
            if start <= t < end:
                return start, map_id
        return None, None

    def location(self):
        start, map_id = self._visit(self.clock())
        if map_id is None:
            return None, None, False
        return map_id, 40_000 + (self.clock() - start), True

    def map_name(self, map_id):
        return NAMES.get(map_id)

    def begin_span(self):
        self.book.begin_span()

    def capabilities(self):
        _, map_id = self._visit(self.clock())
        events = "off" if (self.attempt, map_id) == ("B", VAULT) else "cooperative"
        return dict(compass=dict(radius=5000.0, status="declared"), events=events,
                    kinds=sorted(KINDS), party_roles=True)

    # Scene -------------------------------------------------------------------

    def _rows(self, t):
        _, map_id = self._visit(t)
        a = self.attempt == "A"
        if map_id == OUTPOST:
            return [_self(1, x=0.0, y=0.0, hp=1.0, energy=1.0),
                    dict(native=2, kind="npc_minipet", model=20, profile=_profile("npc_minipet"),
                         state=_living("npc_minipet", x=50.0, y=50.0, hp=1.0)),
                    _hero(3, x=-50.0, y=0.0, hp=1.0)]
        if map_id == HOLLOW:
            pause = (3200, 3700) if a else (3400, 3650)
            x = 0.4 * (t - 2000 - _overlap(t, pause))
            moving = not (pause[0] <= t < pause[1])
            casting = pause[0] <= t < pause[1]
            if a:
                target = 13 if 3000 <= t < 5500 else None
                hp = 0.9
            else:
                target = 13 if 3000 <= t < 5500 else 14 if 5500 <= t < 6500 else None
                hp = 0.9 if t < 3650 else 0.7
            rows = [_self(11, x=x, y=0.0, hp=hp, energy=0.8, moving=moving, casting=casting,
                          casting_skill=(11 if a else 12) if casting else None, target=target),
                    # In B the hero's health is unreadable from 4000 ms to 6000 ms: carried, then stale.
                    _hero(12, x=x - 100.0, y=50.0, hp=None if not a and 4000 <= t < 6500 else 1.0, moving=moving),
                    dict(native=15, kind="gadget", model=7, profile={},
                         state=dict.fromkeys(OBJECT_STATE) | dict(x=1900.0, y=50.0, plane=0))]
            if a:
                enemy_hp = 1.0 if t < 3700 else 0.6 if t < 4900 else 0.0
                rows.append(dict(native=13, kind="enemy", model=6, profile=_profile("enemy", level=12),
                                 state=_living("enemy", x=1000.0, y=100.0, hp=enemy_hp, dead=t >= 4900)))
            elif t < 5500:
                rows.append(dict(native=13, kind="enemy", model=6, profile=_profile("enemy", level=12),
                                 state=_living("enemy", x=1000.0, y=100.0, hp=None if t == 3000 else 1.0)))
            else:
                # Same model at the same place under a new handle: never merged with the earlier track.
                rows.append(dict(native=14, kind="enemy", model=6, profile=_profile("enemy", level=12),
                                 state=_living("enemy", x=1000.0, y=100.0, hp=1.0)))
            return rows
        if map_id == VAULT:
            if a:
                y = min(800.0, 0.4 * (t - 7500))
                me = _self(21, x=0.0, y=y, hp=0.9, energy=0.8, moving=y < 800.0)
            else:
                y = 0.4 * (min(t, 8250) - 7500)
                casting = 8250 <= t < 8750
                # Energy unreadable from 8000 ms (carried within the freshness limit); max energy never read.
                me = _self(21, x=0.0, y=y, hp=0.7, energy=0.8 if t < 8000 else None, max_energy=None,
                           moving=t < 8250, casting=casting, casting_skill=13 if casting else None)
            return [me, _hero(22, x=-100.0, y=y - 50.0, hp=1.0, moving=me["state"]["moving"])]
        return []

    def capture(self, t_ms, previous_ms, span_start_ms):
        raw = self._rows(t_ms)
        rows = [dict(native=r["native"], kind=r["kind"], model=r["model"], signal=None, state=r["state"],
                     read_profile=lambda p=r["profile"]: dict(p)) for r in raw]
        tracks, local = self.book.observe(t_ms, rows)
        lower = max(previous_ms, span_start_ms - 1)
        _, map_id = self._visit(t_ms)
        competing = t_ms in DROPPED[self.attempt]
        if self.capabilities()["events"] == "off":
            events, risks = [], dict(array_full=False, competing_reader=False, possibly_full=False,
                                     unsupported=False)
        else:
            script = [dict(t_ms=e["t_ms"], code=e["code"], value=e["value"], magnitude=e.get("magnitude", 0.0),
                           agent=e["agent"] if e["agent"] in local else None,
                           target=e["target"] if e["target"] in local else None)
                      for e in EVENTS[self.attempt]
                      if lower < e["t_ms"] <= t_ms and not e.get("drained")]
            window = event_window(script, local, competing_reader=competing)
            events = window["events"]
            risks = dict(array_full=False, competing_reader=window["competing_reader"],
                         possibly_full=window["possibly_full"], unsupported=window["unsupported"])
        quests = []
        if previous_ms == -1 and map_id in (OUTPOST, HOLLOW, VAULT):
            quests.append(dict(t_ms=t_ms, quest=QUEST, state="active"))
        quests += [dict(q) for q in QUESTS[self.attempt] if lower < q["t_ms"] <= t_ms]
        return dict(t_ms=t_ms, instance_ms=self.location()[1], tracks=tracks, events=events,
                    interactions=[], quests=quests, risks=risks)


class _Clock:
    def __init__(self):
        self.ms = 0

    def seconds(self):
        return self.ms / 1000

    def elapsed(self):
        return self.ms


class _FixedSecrets:
    """Deterministic session identifiers for this fictional fixture only."""

    def __init__(self, label):
        self.label, self.count = label, 0

    def token_hex(self, size):
        self.count += 1
        return sha256(f"{FIXTURE}/{self.label}/{self.count}".encode()).hexdigest()[:2 * size]


@contextmanager
def _fixed_identifiers(label):
    with mock.patch.object(world_store, "secrets", _FixedSecrets(label)):
        yield


def record_attempt(home, attempt, until=None):
    """Record one attempt through WorldRecorder and return the saved manifest path."""
    until = UNTIL[attempt] if until is None else until
    clock = _Clock()
    world = RouteAttempt(clock.elapsed, attempt)
    with _fixed_identifiers(f"{attempt}/{until}"):
        recorder = WorldRecorder(world, home, clock=clock.seconds, interval_ms=INTERVAL_MS)
        try:
            recorder.start()
            t = 0
            while t < until:
                t += INTERVAL_MS
                clock.ms = t
                recorder.tick()
            recorder.stop()
            while recorder.saving is not None:
                recorder.saving.result(timeout=30)
                recorder.tick()
            if recorder.last_saved is None:
                raise RuntimeError("Nothing recorded")
            return Path(recorder.last_saved["path"])
        finally:
            recorder.close()


def generate(home):
    """SYN-RUN-01: attempt A then attempt B. Returns their manifest paths."""
    return [record_attempt(home, "A"), record_attempt(home, "B")]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("home", nargs="?", default=str(ROOT / ".local" / "syn-run-01"))
    args = parser.parse_args(argv)
    for path in generate(Path(args.home)):
        print(path)


if __name__ == "__main__":
    main()
