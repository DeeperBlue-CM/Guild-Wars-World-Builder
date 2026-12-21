"""Py4GW Reforged world source. Read-only. All host objects are supplied by the widget.

One sample reads every supported population: the local character, the six
allegiance groups, gadgets and ground items. Other players are filtered
before any track exists. No host string, name, account field or handle is
retained. See docs/host-capabilities.md for each API and its limits.
"""
from .profiles import INDIRECT, _number, uint, valid_id
from .reforged_conditions import ReforgedConditions
from .reforged_equipment import equipment_models, equipment_signal
from .reforged_events import ReforgedEvents
from .reforged_names import label, name_ref
from .world_book import WorldBook
from .world_schema import ALLEGIANCE_KIND, KINDS, LIVING_PROFILE, SELF_PROFILE, SKILL_SLOTS, IncompleteSample

ARRAY_LIMIT = 300            # Per-group cap of the inspected build (ShMem constants).
COMPASS_RADIUS = 5000.0      # Range.Compass. A host constant, not verified visibility.
MERCENARY_HEROES = range(28, 36)
GROUPS = ((1, "GetAllyArray"), (2, "GetNeutralArray"), (3, "GetEnemyArray"),
          (4, "GetSpiritPetArray"), (5, "GetMinionArray"), (6, "GetNPCMinipetArray"))
_FLAGS = {"bleeding": "is_bleeding", "crippled": "is_crippled", "poisoned": "is_poisoned",
          "deep_wound": "is_deep_wounded", "conditioned": "is_conditioned", "enchanted": "is_enchanted",
          "hexed": "is_hexed", "weapon_spell": "is_weapon_spelled", "knocked_down": "is_knocked_down",
          "moving": "is_moving", "attacking": "is_attacking", "casting": "is_casting", "dead": "is_dead"}


def _get(record, name):
    """Missing optional data is unknown. Never echo a host exception."""
    try:
        return getattr(record, name, None)
    except Exception:
        return None


def _call(owner, name, *args):
    function = _get(owner, name)
    if not callable(function):
        return None
    try:
        return function(*args)
    except Exception:
        return None


def _flag(value):
    return value if type(value) is bool else None


def _num(value):
    return _number(value) if type(value) in (int, float) else None


def _non_player(agent, living, native, allegiance):
    """Same evidence as the v4 recorder: a living, non-player, non-login record."""
    login = _get(living, "login_number")
    return (_get(agent, "is_living_type") is True
            and valid_id(_get(agent, "agent_id")) == native
            and valid_id(_get(living, "agent_id")) == native
            and uint(login) and login == 0
            and _get(living, "is_player") is False
            and _get(living, "is_npc") is True
            and (not hasattr(living, "agent_model_type") or valid_id(_get(living, "agent_model_type")) == 0x2000)
            and valid_id(_get(living, "allegiance")) == allegiance)


def _is_self(agent, living, native):
    return (_get(agent, "is_living_type") is True and valid_id(_get(agent, "agent_id")) == native
            and valid_id(_get(living, "agent_id")) == native)


class ReforgedWorld:
    source = "py4gw-reforged"

    def __init__(self, maps, arrays, agents, *, native_agent=None, skillbar=None, party=None,
                 events=None, item_api=None, effects=None, skill=None, system=None, local_names=False,
                 props=None, utc=None, progress=None):
        self.maps, self.arrays, self.agents = maps, arrays, agents
        if callable(progress):
            self.progress = progress          # Quest log and mission progress, see world_progress.
        if callable(props):
            self.map_props = props            # Map decor reader, see world_props.HostProps.
        if callable(utc):
            self.utc_now = utc                # Computer clock, seconds since 1970 UTC, see world_clock.
        self.native_agent = native_agent      # PyAgent module: controlled character and target.
        self.names_player = False             # The host has named the controlled character at least once.
        self.skillbar = skillbar              # PySkillbar.Skillbar class, snapshot per call.
        self.party = party                    # PyParty.PyParty class, snapshot per call.
        self.item_api = item_api
        self.system = system                  # PySystem: get_tick_count64.
        self.events = events if events is not None else ReforgedEvents()
        self.conditions = ReforgedConditions(effects, skill)
        self.local_names = local_names
        self.book = WorldBook()
        self._labels = {}
        self._origin = None
        self._tick = None
        self.diagnostic = ""

    # Session clock ---------------------------------------------------------

    def begin_session(self):
        self.events.begin()
        self._labels = {}
        self._tick = None
        self._origin = self._read_tick()

    def _read_tick(self):
        tick = _call(self.system, "get_tick_count64")
        if not uint(tick) or (self._tick is not None and tick < self._tick):
            return None
        self._tick = tick
        return tick

    def session_ms(self):
        """Host tick milliseconds since begin_session, or None to use the wall clock.

        The event reader's own clock is preferred so frame and event times share
        one origin, as in v4 visits.
        """
        elapsed = getattr(self.events, "elapsed_ms", None)
        if callable(elapsed) and getattr(self.events, "_host", None) is not None:
            return elapsed()
        if self._origin is None:
            return None
        tick = self._read_tick()
        return None if tick is None else tick - self._origin

    # Location --------------------------------------------------------------

    def location(self):
        if _call(self.maps, "IsMapReady") is not True or _call(self.maps, "IsMapLoading") is True:
            return None, None, False
        map_id = valid_id(_call(self.maps, "GetMapID"))
        uptime = _call(self.maps, "GetInstanceUptime")
        return map_id, uptime if uint(uptime) else None, map_id is not None

    def map_name(self, map_id):
        name = _call(self.maps, "GetMapName", map_id)
        if type(name) is str and name != "Unknown Map ID" and "#" not in name and "%" not in name:
            return name
        return None

    def begin_span(self):
        self.book.begin_span()
        self.conditions.begin()

    def capabilities(self):
        events = self.events
        mode = "off"
        host = getattr(events, "_host", None)
        if host is not None and host[0] is not None and _call(host[0], "is_enabled") is True:
            mode = "peek"
        elif getattr(events, "_supplier", None) is not None:
            mode = "cooperative"
        kinds = {"gadget", "item", *ALLEGIANCE_KIND.values()}
        if self.native_agent is not None:
            kinds.add("self")
        return dict(compass=dict(radius=COMPASS_RADIUS, status="declared"), events=mode,
                    kinds=sorted(k for k in KINDS if k in kinds), party_roles=self.party is not None)

    def local_labels(self):
        return {key: value for key, value in self._labels.items() if value}

    # Capture ---------------------------------------------------------------

    def _roles(self):
        roles = {}
        if self.party is None:
            return roles
        try:
            snapshot = self.party()
            for hero in _get(snapshot, "heroes") or ():
                native = valid_id(_get(hero, "agent_id"))
                if native:
                    roles[native] = "mercenary" if _get(hero, "hero_id") in MERCENARY_HEROES else "hero"
            for henchman in _get(snapshot, "henchmen") or ():
                native = valid_id(_get(henchman, "agent_id"))
                if native:
                    roles[native] = "henchman"
        except Exception:
            return {}
        return roles

    def _living_profile(self, kind, native, living, roles):
        profile = dict.fromkeys(SELF_PROFILE if kind == "self" else LIVING_PROFILE)
        for key in ("primary", "secondary", "level"):
            profile[key] = valid_id(_get(living, key))
        if kind != "self":
            ref = name_ref(self.agents, native, living)
            profile["name_ref"] = ref
            if ref is not None and self.local_names and (ref in self._labels or len(self._labels) < 4096):
                text = label(self.agents, native, living, ref)
                if text:
                    self._labels[ref] = text if self._labels.get(ref, text) == text else None
            profile.update(equipment_models(living, self.item_api))
        profile["role"] = roles.get(native)
        if kind == "self":
            profile["skillbar"], profile["attributes"] = self._skills(native)
        return profile

    def _skills(self, native):
        bar = None
        if self.skillbar is not None:
            try:
                snapshot = self.skillbar()
                if valid_id(_get(snapshot, "agent_id")) == native:
                    skills = list(_get(snapshot, "skills") or ())
                    if len(skills) == SKILL_SLOTS:
                        bar = [valid_id(_get(_get(s, "id"), "id")) for s in skills]
            except Exception:
                bar = None
        attributes = None
        rows = _call(self.agents, "GetAttributes", native)
        if type(rows) in (list, tuple):
            values = {}
            for row in rows:
                key = _get(row, "attribute_id")
                if uint(key) and key not in values:
                    base, total = _get(row, "level_base"), _get(row, "level")
                    values[key] = [key, base if uint(base) else None, total if uint(total) else None]
            attributes = [values[k] for k in sorted(values)] or None
        return bar, attributes

    def _self_extras(self, native):
        target = valid_id(_call(self.native_agent, "get_target_id"))
        recharge = adrenaline = None
        if self.skillbar is not None:
            try:
                snapshot = self.skillbar()
                skills = list(_get(snapshot, "skills") or ())
                if valid_id(_get(snapshot, "agent_id")) == native and len(skills) == SKILL_SLOTS:
                    recharge = [v if uint(v := _get(s, "get_recharge")) else None for s in skills]
                    adrenaline = [_num(_get(s, "adrenaline_a")) for s in skills]
            except Exception:
                recharge = adrenaline = None
        return dict(target=target, recharge=recharge, adrenaline=adrenaline)

    def _living_state(self, kind, native, agent, living, allegiance):
        pos, velocity = _get(agent, "pos"), _get(agent, "velocity")
        x, y = _num(_get(pos, "x")), _num(_get(pos, "y"))
        if x is None or y is None:
            return None
        owner = valid_id(_get(living, "owner"))
        plane = _get(pos, "zplane")
        state = dict(x=x, y=y, z=_num(_get(agent, "z")), orientation=_num(_get(agent, "rotation_angle")),
                     vx=_num(_get(velocity, "x")), vy=_num(_get(velocity, "y")),
                     hp=_num(_get(living, "hp")), max_hp=_num(_get(living, "max_hp")),
                     hp_regen=_num(_get(living, "hp_pips")), energy=_num(_get(living, "energy")),
                     max_energy=_num(_get(living, "max_energy")),
                     energy_regen=_num(_get(living, "energy_regen")),
                     plane=plane if uint(plane) else None, owner=owner if owner != native else None,
                     allegiance=valid_id(allegiance))
        state.update({key: _flag(_get(living, attr)) for key, attr in _FLAGS.items()})
        state["casting_skill"] = valid_id(_get(living, "skill")) if state["casting"] is True else None
        observed = self.conditions.observe(native, living) if kind != "self" else {}
        state.update({key: True if observed.get(key) is True else None for key in INDIRECT})
        if kind == "self":
            state.update(self._self_extras(native))
        return state

    def _object(self, native, kind):
        agent = _call(self.agents, "GetAgentByID", native)
        expected = "is_gadget_type" if kind == "gadget" else "is_item_type"
        if _get(agent, expected) is not True or valid_id(_get(agent, "agent_id")) != native:
            return None
        pos = _get(agent, "pos")
        x, y = _num(_get(pos, "x")), _num(_get(pos, "y"))
        if x is None or y is None:
            return None
        if kind == "gadget":
            model = valid_id(_call(self.agents, "GetGadgetID", native))
        else:
            model = None
            item_id = valid_id(_call(self.agents, "GetItemAgentItemID", native))
            if item_id and self.item_api is not None:
                item = _call(self.item_api, "PyItem", item_id)
                model = valid_id(_get(item, "model_file_id"))
        plane = _get(pos, "zplane")
        return dict(native=native, kind=kind, model=model, signal=None, read_profile=dict,
                    state=dict(x=x, y=y, z=_num(_get(agent, "z")), plane=plane if uint(plane) else None))

    def capture(self, t_ms, previous_ms, span_start_ms):
        """Raise on an unreadable source. The recorder then breaks the span."""
        array_full = False
        candidates = {}
        for allegiance, getter in GROUPS:
            group = _call(self.arrays, getter)
            if type(group) not in (list, tuple):
                raise ValueError("Source unavailable")
            array_full |= len(group) >= ARRAY_LIMIT
            for native in group:
                if valid_id(native) and candidates.setdefault(native, allegiance) != allegiance:
                    raise ValueError("Inconsistent groups")
        me = valid_id(_call(self.native_agent, "get_controlled_character_id")) if self.native_agent else None
        self.names_player |= me is not None
        roles = self._roles()
        rows = []
        for native, allegiance in sorted(candidates.items()):
            agent = _call(self.agents, "GetAgentByID", native)
            living = _call(self.agents, "GetLivingAgentByID", native)
            if native == me:
                if not _is_self(agent, living, native):
                    continue
                kind = "self"
            elif _non_player(agent, living, native, allegiance):
                kind = ALLEGIANCE_KIND[allegiance]
            else:
                continue  # Other players and unreadable records never become tracks.
            state = self._living_state(kind, native, agent, living, allegiance)
            if state is None:
                continue
            model = valid_id(_get(living, "player_number")) if kind != "self" else valid_id(
                _call(self.agents, "GetModelID", native))
            signal = (equipment_signal(living) if kind != "self" else None, roles.get(native),
                      valid_id(_get(living, "level")))
            rows.append(dict(native=native, kind=kind, model=model, signal=signal, state=state,
                             read_profile=lambda k=kind, n=native, lv=living: self._living_profile(k, n, lv, roles)))
        if me and me not in candidates:
            # The controlled character may be absent from the ally array on some builds.
            agent = _call(self.agents, "GetAgentByID", me)
            living = _call(self.agents, "GetLivingAgentByID", me)
            if _is_self(agent, living, me):
                state = self._living_state("self", me, agent, living, _get(living, "allegiance"))
                if state is not None:
                    rows.append(dict(native=me, kind="self", model=valid_id(_call(self.agents, "GetModelID", me)),
                                     signal=None, state=state,
                                     read_profile=lambda lv=living: self._living_profile("self", me, lv, roles)))
        if self.names_player and not any(row["kind"] == "self" for row in rows):
            # Field recordings show whole samples with no agent at all, the
            # controlled character included, while the map is ready, and
            # samples just after a map load that list part of the agents but
            # not the player. A ready map always holds the player: such a read
            # is incomplete, not the world. Writing it would end every track
            # or record a partial crowd. Nothing is published, so identity
            # carries over. A host that never names the player is not judged.
            raise IncompleteSample
        for getter, kind in (("GetGadgetArray", "gadget"), ("GetItemArray", "item")):
            group = _call(self.arrays, getter)
            if type(group) not in (list, tuple):
                continue
            array_full |= len(group) >= ARRAY_LIMIT
            for native in group:
                if valid_id(native) and native not in candidates:
                    row = self._object(native, kind)
                    if row is not None:
                        rows.append(row)
        if not rows:
            # Just after a map load the host can list nothing at all while the
            # controlled character is not known yet. A ready map always holds
            # the player, so this is an incomplete read, not an empty world.
            raise IncompleteSample
        before = self.book.references()
        tracks, local = self.book.observe(t_ms, rows)
        # Events bind only to handles that kept their track since the previous sample.
        stable = {k: v for k, v in local.items() if before.get(k) == v}
        last = getattr(self.events, "_last", previous_ms)
        window = self.events.capture(last, t_ms, stable)
        events = [e for e in window["events"] if e["t_ms"] >= span_start_ms and e["t_ms"] > previous_ms]
        self.diagnostic = getattr(self.events, "diagnostic", "")
        uptime = _call(self.maps, "GetInstanceUptime")
        return dict(t_ms=t_ms, instance_ms=uptime if uint(uptime) else None, tracks=tracks, events=events,
                    interactions=[], quests=[],
                    risks=dict(array_full=array_full, competing_reader=window["competing_reader"],
                               possibly_full=window["possibly_full"], unsupported=window["unsupported"]))
