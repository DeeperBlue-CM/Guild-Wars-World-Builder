"""Synthetic dialogue evidence scoped to one map occurrence and interaction."""
from .profiles import require, uint, valid_id


def quest_state(quest_id, active, completed):
    require(uint(quest_id, 1))
    if completed is True:
        return "completed"
    if completed is False and valid_id(active) == quest_id:
        return "active"
    return "unknown"


class Interactions:
    """Only explicit correlation joins an offered action, a send and a confirmed result."""

    def __init__(self):
        self._active = None
        self._next_id = 1

    def begin(self, instance, subject, *, context=None, dialog=None, authoritative=False,
              offered=(), inferred=(), gadget=False):
        require(uint(instance, 1) and uint(subject, 1) and type(gadget) is bool)
        require(type(offered) in (tuple, list) and type(inferred) in (tuple, list))
        require(all(uint(i, 1) for i in (*offered, *inferred)))
        reference = valid_id(dialog) if authoritative is True else None
        current = dict(instance=instance, subject=subject, interaction=self._next_id,
                       gadget=gadget, context=valid_id(context), dialogue=reference,
                       offered=sorted(set(offered)), inferred=sorted(set(inferred) - set(offered)))
        self._active = (instance, subject, self._next_id, frozenset(offered), None)
        self._next_id += 1
        return current

    def end(self):
        self._active = None

    def sent(self, instance, subject, interaction, choice):
        require(all(uint(i, 1) for i in (instance, subject, interaction, choice)))
        scope = (instance, subject, interaction)
        if self._active is None or self._active[:3] != scope or self._active[4] is not None:
            return None
        self._active = (*self._active[:4], choice)
        return dict(interaction=interaction, sent=choice, offered_natively=choice in self._active[3])

    def confirmed(self, instance, subject, interaction, choice, result):
        require(all(uint(i, 1) for i in (instance, subject, interaction, choice, result)))
        if (self._active is None or self._active[:3] != (instance, subject, interaction)
                or self._active[4] != choice):
            return None
        self.end()
        return dict(interaction=interaction, response=result, for_choice=choice)
