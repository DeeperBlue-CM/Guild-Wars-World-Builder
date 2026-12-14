"""Read-only Reforged observations. All host dependencies are supplied by the widget."""
from .dialogue_evidence import Interactions
from .profiles import FLAGS, INDIRECT, ProfileBook, _number, require, uint, valid_id
from .provider import Reforged
from .reforged_conditions import ReforgedConditions
from .reforged_equipment import SLOTS, equipment_layout, equipment_models, equipment_signal
from .reforged_events import ReforgedEvents
from .reforged_names import label, name_ref
from .rich_validation import validate_frame

_FLAGS = {key: "is_" + key for key in FLAGS}
_FLAGS.update(deep_wound="is_deep_wounded", weapon_spell="is_weapon_spelled")
EXTRA_NPC_GROUPS = ((1, "GetAllyArray"), (2, "GetNeutralArray"))


def _field(record, name):
    """Missing optional data is unknown. Never echo a host exception."""
    try:
        return getattr(record, name, None)
    except Exception:
        return None


def _dialogue_key(active):
    subject = valid_id(_field(active, "agent_id"))
    context = valid_id(_field(active, "context_dialog_id"))
    dialog = (valid_id(_field(active, "dialog_id"))
              if _field(active, "dialog_id_authoritative") is True else None)
    if subject and (context or dialog):
        return subject, context, dialog
    return None


def _dialogue(dialogs):
    """Use only the explicit numeric fields of Py4GWCoreLib.Dialog wrappers."""
    try:
        key = _dialogue_key(dialogs.get_active_dialog())
        if key is None:
            return None
        offered, inferred = set(), set()
        get_buttons = _field(dialogs, "get_active_dialog_buttons")
        for button in (get_buttons() if callable(get_buttons) else ()):
            choice = valid_id(_field(button, "dialog_id"))
            if not choice:
                continue
            native = _field(button, "native")
            if native is not None and valid_id(_field(native, "dialog_id")) == choice:
                offered.add(choice)
            else:
                inferred.add(choice)
        if key == _dialogue_key(dialogs.get_active_dialog()):
            return (*key, tuple(sorted(offered)), tuple(sorted(inferred - offered)))
    except Exception:
        pass
    return None


def _eligible(agent, living, native, allegiance):
    # Check the living record itself. IsNPC() can report true for missing data.
    login = getattr(living, "login_number", None)
    return (getattr(agent, "is_living_type", None) is True
            and valid_id(getattr(agent, "agent_id", native)) == native
            and valid_id(getattr(living, "agent_id", native)) == native
            and uint(login) and login == 0
            and getattr(living, "is_player", False) is False
            and getattr(living, "is_npc", True) is True
            and (not hasattr(living, "agent_model_type") or valid_id(living.agent_model_type) == 0x2000)
            and valid_id(getattr(living, "allegiance", None)) == allegiance)


class RichReforged(Reforged):
    """One category per visit. Failed captures interrupt continuity until begin()."""

    def __init__(self, maps, arrays, agents, dialogs, quests=None, quest_ids=(), *, events=None,
                 item_api=None, effects=None, skill=None, local_names=False):
        # Reforged.__init__ dispatches to begin(). Do not sample the host clock
        # until the controller explicitly starts a visit.
        self.events = ReforgedEvents()
        self.conditions = ReforgedConditions(effects, skill)
        self.item_api = item_api
        self.local_names = local_names
        super().__init__(maps, arrays, agents, dialogs, quests, quest_ids)
        if events is not None:
            self.events = events

    def begin(self):
        super().begin()
        self._book = ProfileBook()
        self._interactions = Interactions()
        self._last_dialogue = None
        self._quest_states = {}
        self._category = None
        self._npc_counts = None
        self._failed = False
        self.conditions.begin()
        self._labels = {}
        self._seen_names = set()
        self._seen_slots = set()
        self._seen_conditions = set()
        self.profile_detail = None
        self._layouts = set()
        self.events.begin()

    def _profile(self, native, living):
        profile = {k: _field(living, k) for k in ("primary", "secondary", "level")}
        ref = name_ref(self.agents, native, living)
        profile["name_ref"] = ref
        if ref is not None:
            self._seen_names.add(ref)
            if self.local_names and (ref in self._labels or len(self._labels) < 4096):
                text = label(self.agents, native, living, ref)
                if text:
                    # Conflicting resolutions (e.g. a language change) stay hidden.
                    self._labels[ref] = text if self._labels.get(ref, text) == text else None
        self._layouts.add(equipment_layout(living))
        profile.update(equipment_models(living, self.item_api))
        self._seen_slots.update(k for k in SLOTS if profile.get(k) is not None)
        return profile

    def local_labels(self):
        return {key: value for key, value in self._labels.items() if value}

    @property
    def profile_summary(self):
        if self._category is None or self._failed:
            return ""
        report = (f"Réf. de nom · {len(self._seen_names)}   Emplacements vus · {len(self._seen_slots)}/9"
                  f"   Conditions attestées · {len(self._seen_conditions)}/6")
        if self._npc_counts is not None:
            counts = self._npc_counts
            report = (f"Dernier relevé · Alliés {counts.get(1, '?')} · Neutres {counts.get(2, '?')}"
                      f" · PNJ ou miniatures {counts[6]}\n" + report)
        if "incompatible" in self._layouts:
            report += "   Structure d’équipement incompatible, lecture séparée des mains si disponible."
        return report

    def capabilities(self):
        result = super().capabilities()
        result["events"] = self.events.diagnostic
        return result

    @property
    def capability_warning(self):
        if self._category is None or self._failed:
            return super().capability_warning
        if "capacity" in self._risks:
            return "Liste possiblement saturée. Couverture inconnue."
        if self._status.get("availability") == "empty":
            return "Liste vide. Visibilité inconnue."
        if "minipet_ambiguous" in self._risks:
            return "Py4GW regroupe PNJ et miniatures. " + self.events.diagnostic
        return "Fraîcheur inconnue. " + self.events.diagnostic

    def _candidates_by_allegiance(self, category):
        # The global list can saturate even when only a few enemies are visible.
        total = _field(self.arrays, "GetAgentArray")
        if callable(total) and len(total()) >= self.SHARED_LIMIT:
            self._risks.add("capacity")
        ids, _ = self._candidates(category)
        groups = [(3 if category == "enemy" else 6, ids)]
        if category == "npc":
            for allegiance, name in EXTRA_NPC_GROUPS:
                getter = _field(self.arrays, name)
                if callable(getter):
                    groups.append((allegiance, getter()))
        candidates = {}
        self._npc_counts = {key: 0 for key, _ in groups} if category == "npc" else None
        for allegiance, group in groups:
            require(type(group) in (tuple, list))
            for native in group:
                if valid_id(native):
                    require(candidates.setdefault(native, allegiance) == allegiance)
        if len(candidates) >= self.SHARED_LIMIT:
            self._risks.add("capacity")
        if "capacity" in self._risks:
            self._status["capacity"] = "possibly_full"
        return candidates

    def _rows(self, candidates):
        rows, records = [], {}
        for native, allegiance in candidates.items():
            agent = self.agents.GetAgentByID(native)
            if _field(agent, "is_living_type") is not True:
                continue
            living = self.agents.GetLivingAgentByID(native)
            if not _eligible(agent, living, native, allegiance):
                continue
            # Group 6 is mixed. Keep its original allegiance for replay, including
            # silent non-players. Dialogues are events, never a presence filter.
            pos, velocity = _field(agent, "pos"), _field(agent, "velocity")
            x, y = _number(_field(pos, "x")), _number(_field(pos, "y"))
            if x is None or y is None:
                continue
            model = valid_id(_field(living, "player_number"))
            if not hasattr(living, "player_number") and callable(_field(self.agents, "GetModelID")):
                model = valid_id(self.agents.GetModelID(native))
            owner = valid_id(_field(living, "owner"))
            row = dict(native=native, npc=True, login=0, model=model, allegiance=allegiance,
                       x=x, y=y, z=_field(agent, "z"), plane=_field(pos, "zplane"),
                       orientation=_field(agent, "rotation_angle"), vx=_field(velocity, "x"),
                       vy=_field(velocity, "y"), owner=owner if owner != native else None,
                       weapon_signal=equipment_signal(living), skill=_field(living, "skill"),
                       hp_regen=_field(living, "hp_pips"), energy_regen=_field(living, "energy_regen"))
            for key in ("hp", "energy", "max_hp", "max_energy"):
                row[key] = _field(living, key)
            row.update({name: _field(living, attr) for name, attr in _FLAGS.items()})
            row.update(self.conditions.observe(native, living))
            rows.append(row)
            if self._npc_counts is not None:
                self._npc_counts[allegiance] += 1
                if allegiance == 6:
                    self._risks.add("minipet_ambiguous")
            records[native] = agent, living, model
        return rows, records

    def _opening(self, dialogue, local, now):
        if dialogue is None or dialogue[0] not in local:
            self._last_dialogue = None
            self._interactions.end()
            return []
        native, context, dialog, offered, inferred = dialogue
        key = local[native], context, dialog, offered, inferred
        if self._last_dialogue == key:
            return []
        self._last_dialogue = key
        opening = self._interactions.begin(1, local[native], context=context, dialog=dialog,
                                           authoritative=dialog is not None,
                                           offered=offered, inferred=inferred)
        return [dict(t_ms=now, **opening)]

    def _quest_changes(self, category, now):
        current, _ = self.context(category)
        result = []
        for row in current or ():
            key, state = row["id"], row["state"]
            if self._quest_states.get(key) != state:
                result.append(dict(t_ms=now, quest=key, state=state))
                self._quest_states[key] = state
        return result

    def capture(self, category, t_ms):
        """The controller verifies map and instance continuity around each call."""
        previous = self._book.last_ms
        require(not self._failed and type(category) is str and category in ("npc", "enemy"))
        require(self._category in (None, category) and uint(t_ms, previous + 1))
        self._category = category
        self._status = dict(category=category, availability="unavailable", freshness="unknown",
                            capacity="unknown", dialogue="unconfirmed")
        try:
            candidates = self._candidates_by_allegiance(category)
            dialogue = _dialogue(self.dialogs)
            rows, records = self._rows(candidates)
            before = self._book.references()
            frame = self._book.observe(t_ms, rows, lambda key: self._profile(key, records[key][1]))
            for native, (agent, living, model) in records.items():
                require(_eligible(agent, living, native, candidates[native]))
                require(valid_id(getattr(living, "player_number", model)) == model)
            frame["entities"].sort(key=lambda row: row["local_id"])
            local = self._book.references()
            stable = {k: v for k, v in local.items() if before.get(k) == v}
            frame.update(interactions=self._opening(dialogue, local, t_ms),
                         quests=self._quest_changes(category, t_ms),
                         window=self.events.capture(previous, t_ms, stable))
            validate_frame(frame, previous)
            current = set()
            for entry in frame["entities"]:
                current.update(k for k in INDIRECT if entry["state"][k] is True)
            self._seen_conditions.update(current)
            detail = self._book.coverage(self._labels if self.local_names else None)
            self.profile_detail = dict(detail, current=frozenset(current), seen=frozenset(self._seen_conditions))
        except Exception:
            self.profile_detail = None
            self._failed = True
            self._risks.add("gap")
            raise ValueError("Source unavailable") from None
        self._status["availability"] = "observed" if rows else "filtered" if candidates else "empty"
        if not candidates:
            self._risks.add("visibility_unknown")
        if self._last_dialogue is not None:
            self._status["dialogue"] = "context" if self._last_dialogue[2] is None else "offered_only"
        return frame
