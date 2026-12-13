"""Reforged condition evidence for already filtered NPCs. No host imports."""

from .profiles import INDIRECT

# These are keys in the Reforged SkillID catalogue. Neither the Ailment enum
# nor a visual effect id is in this namespace.
CONDITION_SKILLS = {
    "blindness": 479, "burning": 480, "disease": 483,
    "dazed": 485, "weakness": 486, "cracked_armor": 2077,
}
_NAMES = {
    "blindness": "Blind", "burning": "Burning", "disease": "Disease",
    "dazed": "Dazed", "weakness": "Weakness", "cracked_armor": "Cracked_Armor",
}

# Visual clues only. Native EffectID 29 cannot distinguish these two conditions.
VISUALS = {
    24: ("blindness",), 25: ("burning",), 26: ("disease",), 28: ("dazed",),
    29: ("weakness", "cracked_armor"),
}


def _positive_id(value):
    return type(value) is int and 0 < value < 2**32


def _npc(living):
    login = getattr(living, "login_number", None)
    return (type(login) is int and login == 0
            and getattr(living, "is_player", False) is False
            and getattr(living, "is_npc", True) is True)


def _same_npc(native, living):
    observed = living.agent_id
    return _positive_id(observed) and observed == native and _npc(living)


def visual_signals(living):
    """Return visual hints from a materialized NPC snapshot, or None if unavailable.

    On C2 the native property walks an unbounded linked list. Never evaluate
    that descriptor. The widget can separately read existing 40/41 events.
    """
    try:
        if hasattr(type(living), "_fields_") or not _npc(living):
            return None
        rows = living.visible_effects
        if type(rows) not in (list, tuple):
            return None
        active = set()
        for row in rows:
            if hasattr(type(row), "_fields_"):
                return None
            code, ended = row.id, row.has_ended
            if not _positive_id(code) or type(ended) is not int or ended not in (0, 1):
                return None
            if not ended and code in VISUALS:
                active.add(code)
        return tuple(sorted(active)) if _npc(living) else None
    except Exception:
        return None


class ReforgedConditions:
    """Read each party effect list once per observation, retaining no agent data."""

    visual_signals = staticmethod(visual_signals)

    def __init__(self, effects=None, skill=None):
        self.effects = effects
        self.skill = skill
        self.begin()

    def begin(self):
        # Lookup is lazy: constructing a widget never calls the host.
        self._catalog = None

    def _resolve(self):
        catalog = {}
        for field, expected in CONDITION_SKILLS.items():
            try:
                actual = self.skill.GetID(_NAMES[field])
            except Exception:
                continue
            if _positive_id(actual) and actual == expected:
                catalog[actual] = field
        return catalog

    def observe(self, native, living):
        """Return a row fragment for ProfileBook. No negative evidence is inferred.

        GetEffects resolves the requested recipient in the party effect array.
        Effect.agent_id can designate a caster. Effect.effect_id identifies an
        instance. Only the skill_id of a returned effect is condition evidence.
        """
        result = dict.fromkeys(INDIRECT)
        result["effects_covered"] = False
        if self.effects is None or self.skill is None or not _positive_id(native):
            return result
        try:
            if not _same_npc(native, living):
                return result
            if self._catalog is None:
                self._catalog = self._resolve()
            if not self._catalog:
                return result
            effects = self.effects.GetEffects(native)
            if type(effects) not in (list, tuple):
                return result
            seen = set()
            for effect in effects:
                skill_id = effect.skill_id
                if not _positive_id(skill_id):
                    return result
                if skill_id in self._catalog:
                    seen.add(self._catalog[skill_id])
            if not _same_npc(native, living):
                return result
        except Exception:
            # Host exceptions can contain private text. Never retain or log it.
            return result
        for field in seen:
            result[field] = True
        result["effects_covered"] = bool(seen)
        return result
