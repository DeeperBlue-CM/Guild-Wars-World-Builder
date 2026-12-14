"""SYN-WORLD-01. A scripted, fictional world for the recorder without a game.

Everything here is invented: map numbers, models, skills and positions.
The same filtering contract as the host source applies: the unrelated player
in the script must never reach a track.
"""
from .agent_events import event_window
from .world_book import WorldBook
from .world_schema import KINDS, LIVING_PROFILE, LIVING_STATE, OBJECT_STATE, SELF_PROFILE, SELF_STATE

LOADING = (3000, 3600)      # Loading screen between the two fictional maps.
MAPS = (7, 8)
NAMES = {7: "Synthetic Glade", 8: "Synthetic Ridge"}


def _living(kind, **values):
    fields = SELF_STATE if kind == "self" else LIVING_STATE
    state = dict.fromkeys(fields)
    state.update(dead=False, moving=False, attacking=False, casting=False, knocked_down=False,
                 bleeding=False, crippled=False, poisoned=False, deep_wound=False, conditioned=False,
                 enchanted=False, hexed=False, weapon_spell=False, z=0.0, plane=0,
                 orientation=0.0, vx=0.0, vy=0.0)
    state.update(values)
    return state


def _profile(kind, **values):
    profile = dict.fromkeys(SELF_PROFILE if kind == "self" else LIVING_PROFILE)
    profile.update(values)
    return profile


class SyntheticWorld:
    """Host double with the world-source interface. clock() returns elapsed ms."""

    source = "synthetic"

    def __init__(self, clock, *, restart_on_session=False):
        self._raw_clock = clock
        self._offset = 0
        self.restart_on_session = restart_on_session
        self.book = WorldBook()
        self.excluded = 0
        self.failures = set()   # Times (ms) at which capture raises, for tests.

    def clock(self):
        return self._raw_clock() - self._offset

    def begin_session(self):
        """In the widget demo, every recording replays the script from the start."""
        if self.restart_on_session:
            self._offset = self._raw_clock()

    # Location ------------------------------------------------------------

    def _map(self, t):
        if t < LOADING[0]:
            return MAPS[0]
        if t < LOADING[1]:
            return None
        return MAPS[1]

    def location(self):
        t = self.clock()
        map_id = self._map(t)
        if map_id is None:
            return None, None, False
        origin = 50_000 if map_id == MAPS[0] else 1_000 - LOADING[1]
        return map_id, origin + t, True

    def map_name(self, map_id):
        return NAMES.get(map_id)

    def begin_span(self):
        self.book.begin_span()

    def capabilities(self):
        return dict(compass=dict(radius=5000.0, status="declared"), events="cooperative",
                    kinds=sorted(KINDS), party_roles=True)

    # Capture ---------------------------------------------------------------

    def _raw(self, t):
        map_id = self._map(t)
        rows = []
        if map_id == MAPS[0]:
            x = -1000.0 + 0.3 * t
            recharge = [None] * 8
            recharge[0] = max(0, 5000 - (t - 1000)) if t >= 1000 else 0
            rows.append(dict(native=101, kind="self", model=1,
                             profile=_profile("self", level=20, primary=1, secondary=None, role=None,
                                              skillbar=[11, 12, 13, 14, 15, 16, 17, 18],
                                              attributes=[[1, 12, 12], [3, 8, 9]]),
                             state=_living("self", x=x, y=0.0, vx=300.0, moving=True, hp=0.95, max_hp=480,
                                           energy=0.6, max_energy=30,
                                           target=106 if 500 <= t < 1500 else None,
                                           recharge=recharge, adrenaline=[0.0] * 8)))
            hero_hp = None if t == 1500 else 0.9
            rows.append(dict(native=102, kind="ally", model=2,
                             profile=_profile("ally", level=20, role="hero", name_ref=901),
                             state=_living("ally", x=x - 150.0, y=60.0, moving=True, hp=hero_hp)))
            if t < 2000:
                rows.append(dict(native=103, kind="ally", model=3,
                                 profile=_profile("ally", level=20, role="henchman", name_ref=902),
                                 state=_living("ally", x=x - 200.0, y=-60.0, moving=True, hp=1.0)))
            # An unrelated player. The filter below must drop it before any track exists.
            rows.append(dict(native=104, kind="ally", model=4, player=True,
                             profile=_profile("ally"), state=_living("ally", x=x + 10.0, y=5.0)))
            rows.append(dict(native=105, kind="npc_minipet", model=5,
                             profile=_profile("npc_minipet", name_ref=903),
                             state=_living("npc_minipet", x=-400.0, y=300.0, hp=1.0)))
            casting = 1000 <= t < 1250
            rows.append(dict(native=106, kind="enemy", model=6,
                             profile=_profile("enemy", level=12, name_ref=904),
                             state=_living("enemy", x=200.0, y=40.0, hp=1.0 if t < 1400 else 0.9,
                                           casting=casting, casting_skill=57 if casting else None)))
            rows.append(dict(native=109, kind="spirit_pet", model=9,
                             profile=_profile("spirit_pet", level=20),
                             state=_living("spirit_pet", x=x - 50.0, y=-20.0, owner=101, hp=1.0)))
            rows.append(dict(native=107, kind="gadget", model=7, profile={},
                             state=dict.fromkeys(OBJECT_STATE) | dict(x=250.0, y=-120.0, plane=0)))
            if t < 2500:
                rows.append(dict(native=108, kind="item", model=8, profile={},
                                 state=dict.fromkeys(OBJECT_STATE) | dict(x=120.0, y=-30.0, plane=0)))
        elif map_id == MAPS[1]:
            local = t - LOADING[1]
            rows.append(dict(native=201, kind="self", model=1,
                             profile=_profile("self", level=20, primary=1, skillbar=[11, 12, 13, 14, 15, 16, 17, 18],
                                              attributes=[[1, 12, 12], [3, 8, 9]]),
                             state=_living("self", x=0.0, y=0.2 * local, vy=200.0, moving=True, hp=1.0,
                                           max_hp=480, energy=0.7, max_energy=30, recharge=[0] * 8,
                                           adrenaline=[0.0] * 8)))
            rows.append(dict(native=202, kind="enemy", model=6, profile=_profile("enemy", level=12, name_ref=904),
                             state=_living("enemy", x=600.0, y=900.0, hp=1.0)))
            rows.append(dict(native=203, kind="npc_minipet", model=10, profile=_profile("npc_minipet"),
                             state=_living("npc_minipet", x=-50.0, y=50.0)))
        return rows

    def _events(self, previous, t, local):
        script = []
        if previous < 1000 <= t:
            script.append(dict(t_ms=1000, code=1, agent=106, target=101, value=57, magnitude=0.0))
        if previous < 1250 <= t:
            script.append(dict(t_ms=1250, code=6, agent=106, target=0, value=0, magnitude=0.0))
        if previous < 1400 <= t:
            # Two genuine equal-time impacts. Never merged.
            for _ in range(2):
                script.append(dict(t_ms=1400, code=30, agent=106, target=101, value=0, magnitude=-0.05))
        rows = [dict(r, agent=r["agent"] if r["agent"] in local else None,
                     target=r["target"] if r["target"] in local else None) for r in script]
        return event_window(rows, local)

    def capture(self, t_ms, previous_ms, span_start_ms):
        if t_ms in self.failures:
            raise ValueError("Source unavailable")
        raw = self._raw(t_ms)
        rows = []
        for row in raw:
            if row.get("player"):
                self.excluded += 1
                continue
            profile = row["profile"]
            rows.append(dict(native=row["native"], kind=row["kind"], model=row["model"],
                             signal=None, state=row["state"], read_profile=lambda p=profile: dict(p)))
        tracks, local = self.book.observe(t_ms, rows)
        window = self._events(max(previous_ms, span_start_ms - 1), t_ms, local)
        events = [e for e in window["events"] if e["t_ms"] >= span_start_ms]
        risks = dict(array_full=False, competing_reader=window["competing_reader"],
                     possibly_full=window["possibly_full"], unsupported=window["unsupported"])
        return dict(t_ms=t_ms, instance_ms=self.location()[1], tracks=tracks, events=events,
                    interactions=[], quests=[], risks=risks)
