"""An existing Py4GW host supplies all observations. No game connection here."""

import math


def _positive(value):
    return value if type(value) is int and 0 < value < 2**64 else None


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


class Synthetic:
    source = "synthetic"
    capability_warning = ""

    def __init__(self):
        self.begin()

    def location(self):
        return None, None

    def begin(self):
        self._step = 0

    def sample(self, category):
        if category == "enemy":
            # Two co-moving synthetic tracks. A shared path alone cannot attest a group.
            self._step += 1
            return [dict(local_id=i, model_id=7, x=12.25 + self._step, y=-8.5 + i,
                         z=0, plane=0, dialogue_ref=None) for i in (1, 2)]
        return [dict(local_id=1, model_id=7, x=12.25, y=-8.5, z=0, plane=0,
                     dialogue_ref=11 if category == "dialogue" else None)]

    def context(self, category):
        if category != "dialogue":
            return None, None
        return [dict(id=3, state="active")], dict(
            id=11, text="Quel sentier voulez-vous suivre ?",
            choices=[dict(id=12, text="Le sentier du lac."), dict(id=13, text="Le col.")],
            selected=None,
        )


class Reforged:
    source = "py4gw-reforged"
    # C2, shared list *before* allegiance, player and category filtering.
    # This is a risk threshold for the inspected build, not a coverage claim.
    SHARED_LIMIT = 300

    def __init__(self, maps, arrays, agents, dialogs, quests=None, quest_ids=()):
        self.maps = maps
        self.arrays = arrays
        self.agents = agents
        self.dialogs = dialogs
        self.quests = quests
        self.quest_ids = tuple(quest_ids)
        if (not all(_positive(i) for i in self.quest_ids)
                or len(set(self.quest_ids)) != len(self.quest_ids)):
            raise ValueError("Invalid quest selection")
        self.begin()

    def begin(self):
        self._previous = {}
        self._next_id = 1
        self._dialogue = None
        self._frame = None
        self._risks = set()
        self._status = {}

    def capabilities(self):
        """Local diagnostics only. Never include a host object, ID, count or message."""
        return dict(self._status, risks=sorted(self._risks), loss_count=None, events="off")

    @property
    def capability_warning(self):
        if self._status.get("availability") == "unavailable":
            return "Source indisponible. Mesure écartée."
        if self._status.get("dialogue") == "unconfirmed":
            return "Dialogue non confirmé. Aucun choix établi."
        if "capacity" in self._risks:
            return "Liste possiblement saturée. Couverture inconnue."
        if self._status.get("availability") == "empty":
            return "Liste vide. Visibilité inconnue."
        if self._status.get("category") == "npc":
            return "PNJ et miniatures confondus. Fraîcheur inconnue."
        return "Fraîcheur et pertes de la source inconnues."

    def location(self):
        if not self.maps.IsMapReady():
            return None, None
        return _positive(self.maps.GetMapID()), _positive(self.maps.GetInstanceUptime())

    def map_names(self, ids):
        # Display only, from the library catalog. Never persist these labels.
        names = {}
        lookup = getattr(self.maps, "GetMapName", None)
        if callable(lookup):
            for map_id in ids:
                try:
                    name = lookup(map_id)
                except Exception:
                    continue
                if (type(name) is str and name.isprintable() and 0 < len(name) <= 128
                        and name != "Unknown Map ID" and "#" not in name and "%" not in name):
                    names[map_id] = name
        return names

    def _candidates(self, category):
        if category == "gadget":
            return self.arrays.GetGadgetArray(), None
        if category == "npc":
            return self.arrays.GetNPCMinipetArray(), None
        if category == "enemy":
            return self.arrays.GetEnemyArray(), None
        if category != "dialogue":
            raise ValueError("Unsupported category")
        active = self.dialogs.get_active_dialog()
        if active is None or active.dialog_id_authoritative is not True:
            return [], None
        ref = _positive(active.dialog_id)
        return ([active.agent_id], ref) if ref else ([], None)

    def _dialogue_snapshot(self, native_id, ref):
        # The API exposes offered buttons. Neither a following dialog nor a
        # button's presence is proof of selection. Ignore all host labels.
        try:
            buttons = self.dialogs.get_active_dialog_buttons()
            ids = dict.fromkeys(i for button in buttons if (i := _positive(button.dialog_id)))
            active = self.dialogs.get_active_dialog()
            if (active is None or active.dialog_id_authoritative is not True
                    or _positive(active.agent_id) != native_id or _positive(active.dialog_id) != ref):
                return None
        except Exception:
            return None
        return dict(id=ref, text=None, choices=[dict(id=i, text=None) for i in ids], selected=None)

    def context(self, category):
        dialogue = self._dialogue if category == "dialogue" else None
        if self.quests is None or not self.quest_ids:
            return None, dialogue
        try:
            active = _positive(self.quests.GetActiveQuest())
        except Exception:
            active = None
        quests = []
        for quest_id in self.quest_ids:
            try:
                complete = self.quests.IsQuestCompleted(quest_id)
            except Exception:
                complete = None
            # A different tracked quest says nothing about absence from the log.
            state = "unknown"
            if complete is True:
                state = "completed"
            elif complete is False and active == quest_id:
                state = "active"
            quests.append(dict(id=quest_id, state=state))
        return quests, dialogue

    def sample(self, category, *, frame_sequence=None, shared_count=None):
        """Optional frame metadata is supplied by offline doubles, never polled here.

        Equal lists cannot establish freshness. A known stale frame must break
        continuity, just like an unreadable source. No additional Py4GW calls.
        """
        self._dialogue = None
        if category not in ("npc", "gadget", "enemy", "dialogue"):
            raise ValueError("Unsupported category")
        self._status = dict(category=category, availability="unavailable", freshness="unknown",
                            capacity="unknown", dialogue="unconfirmed" if category == "dialogue" else None)
        try:
            if frame_sequence is not None:
                if type(frame_sequence) is not int or frame_sequence < 0:
                    raise ValueError
                if self._frame is not None and frame_sequence <= self._frame:
                    self._status["freshness"] = "stale"
                    self._risks.add("stale")
                    raise ValueError
                self._status["freshness"] = "first" if self._frame is None else "advanced"
                self._frame = frame_sequence
            if shared_count is not None and (type(shared_count) is not int or shared_count < 0):
                raise ValueError
            ids, ref = self._candidates(category)
            if ids is None:
                raise ValueError
            candidates = sorted({i for i in ids if _positive(i)})
            if len(candidates) >= self.SHARED_LIMIT or (shared_count or 0) >= self.SHARED_LIMIT:
                self._risks.add("capacity")
                self._status["capacity"] = "possibly_full"
            observations = self._observe(category, candidates, ref)
        except Exception:
            self._previous = {}
            self._dialogue = None
            self._risks.add("gap")
            raise ValueError("Source unavailable") from None
        self._status["availability"] = "observed" if observations else "filtered" if candidates else "empty"
        if not candidates:
            self._risks.add("visibility_unknown")
        if category == "npc":
            self._risks.add("minipet_ambiguous")
        if category == "dialogue":
            if self._dialogue is None:
                self._risks.add("dialogue_unconfirmed")
            else:
                self._status["dialogue"] = "offered_only"
        return observations

    def _observe(self, category, candidates, ref):
        current = {}
        observations = []
        for native_id in candidates:
            agent = self.agents.GetAgentByID(native_id)
            if agent is None:
                continue
            if category == "gadget":
                if not agent.is_gadget_type:
                    continue
                model = _positive(self.agents.GetGadgetID(native_id))
            else:
                if not agent.is_living_type:
                    continue
                living = self.agents.GetLivingAgentByID(native_id)
                # IsNPC() alone also returns true when the underlying record is missing.
                login = getattr(living, "login_number", None)
                if type(login) is not int or login != 0:
                    continue
                model = _positive(self.agents.GetModelID(native_id))

            # GetXYZ() and GetZPlane() use zero as a fallback for missing agents.
            pos = getattr(agent, "pos", None)
            x, y = getattr(pos, "x", None), getattr(pos, "y", None)
            if not _number(x) or not _number(y):
                continue
            z = getattr(agent, "z", None)
            plane = getattr(pos, "zplane", None)
            key = (native_id, model)
            local_id = self._previous.get(key)
            if local_id is None:
                local_id = self._next_id
                self._next_id += 1
            current[key] = local_id
            observations.append(dict(
                local_id=local_id, model_id=model, x=x, y=y,
                z=z if _number(z) else None,
                plane=plane if type(plane) is int and 0 <= plane < 2**64 else None,
                dialogue_ref=ref,
            ))
            if ref is not None:
                self._dialogue = self._dialogue_snapshot(native_id, ref)
        # A disappearing ID cannot reconnect two tracks across an observation gap.
        self._previous = current
        return observations
