"""Numeric Reforged NPC string references and optional local-only labels.

The caller has already selected a non-player from the current map. Never
serialize a label, the host bytes, or a decoding parameter in a visit.
"""
import sys

_TABLE = "Py4GWCoreLib.native_src.internals.string_table"


def _identity(living, native):
    if (type(native) is not int or not 0 < native < 2**32
            or type(living.agent_id) is not int or living.agent_id != native
            or type(living.login_number) is not int or living.login_number != 0
            or living.is_player is not False or living.is_npc is not True
            or type(living.agent_model_type) is not int or living.agent_model_type != 0x2000):
        return None
    model, group = living.player_number, living.allegiance
    if type(model) is int and 0 < model < 2**16 and type(group) is int and group in (1, 2, 3, 6):
        return model, group
    return None


def _current(agents, native, expected):
    # These are host observations. Even repeated checks cannot detect a
    # replacement hidden behind the same cached record in one host frame.
    return _identity(agents.GetLivingAgentByID(native), native) == expected


def _number(words, pos, bits):
    value = 0
    while pos < len(words):
        word = words[pos]
        pos += 1
        digit = (word & 0x7fff) - 0x100
        if digit < 0:
            return None, pos
        value = value * 0x7f00 + digit
        if value >= 1 << bits:
            return None, pos
        if word < 0x8000:
            return value, pos
    return None, pos


def _simple(raw):
    # PyAgent returns little-endian uint16 words including one trailing NUL.
    # Up to three digits for a uint32 index and five for an optional uint64.
    if type(raw) not in (bytes, list, tuple) or not 4 <= len(raw) <= 18 or len(raw) % 2:
        return None
    if any(type(x) is not int or not 0 <= x < 256 for x in raw):
        return None
    words = tuple(raw[i] | raw[i+1] << 8 for i in range(0, len(raw), 2))
    if words[-1] != 0 or words[0] == 0x0ba9:
        return None
    words = words[:-1]
    # Reject ambiguous argument tags, formatted streams and inline literals.
    if any(w < 0x100 or 0x101 <= w <= 0x11f for w in words):
        return None
    ref, end = _number(words, 0, 32)
    if not ref or end > 3:
        return None
    if end < len(words):
        if words[end] < 0x8000 or len(words) - end > 5:
            return None
        extra, end = _number(words, end, 64)
        if extra is None or end != len(words):
            return None
    return ref, words


def _read(agents, native, living, expected):
    if not expected or _identity(living, native) != expected or not _current(agents, native, expected):
        return None
    result = _simple(agents.GetEncNameByID(native))
    if result and _current(agents, native, expected) and _identity(living, native) == expected:
        return result
    return None


def name_ref(agents, native, living):
    """Return a positive catalog index for a simple reference, else unknown."""
    try:
        result = _read(agents, native, living, _identity(living, native))
        return result[0] if result else None
    except Exception:
        # Never pass possibly private upstream errors through to widget logs.
        return None


def label(agents, native, living, reference):
    """Optional, ephemeral label for an already checked reference on this frame."""
    if type(reference) is not int or not 0 < reference < 2**32:
        return None
    try:
        identity = _identity(living, native)
        before = _read(agents, native, living, identity)
        if not before or before[0] != reference:
            return None
        # Agent.py already imports this module on C2. Never initialize a table,
        # resolve dynamic text substitutions or request a general display name.
        table = sys.modules.get(_TABLE)
        if getattr(table, "_string_table_loaded", True) is not True:
            return None
        text = table._decode_codepoints_segment(before[1])
        if (type(text) is not str or not 1 <= len(text) <= 96 or not text.isprintable()
                or text != text.strip() or any(ch in text for ch in "%#<>{}[]")):
            return None
        if _read(agents, native, living, identity) == before:
            return text
    except Exception:
        pass
    return None
