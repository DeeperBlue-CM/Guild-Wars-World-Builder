"""Reforged NPC model references. No host imports, item enumeration or raw memory reads."""

SLOTS = ("weapon", "offhand", "chest", "legs", "head", "feet", "hands", "costume_body", "costume_head")
# Reforged ItemType values, not the separate Agent.weapon_type enumeration.
_HAND_TYPES = (frozenset((2, 5, 15, 22, 26, 27, 32, 35, 36)), frozenset((12, 24)))


def _uint(value, bits, minimum=1):
    return value if type(value) is int and minimum <= value < 1 << bits else None


def _field_type(cls, name):
    return next(field[1] for field in cls._fields_ if field[0] == name)


def _matches(cls, name, offset, size):
    descriptor = getattr(cls, name)
    return descriptor.offset == offset and descriptor.size == size


def equipment_layout(living):
    """Check only class metadata. Never evaluate an unverified equipment property."""
    cls = type(living)
    if not hasattr(cls, "_fields_"):
        # An independent, already materialized row, e.g. the offline source.
        # Do not accept native snapshots whose original stride cannot be verified.
        try:
            return "materialized" if "equipment" in vars(living) else "unknown"
        except Exception:
            return "unknown"
    try:
        # Follow the declaration's Python types, never an address or pointer value.
        equipment = _field_type(cls, "equipment_ptr_ptr")._type_._type_
        union = _field_type(equipment, "items_union")
        array = _field_type(union, "items")
        item = array._type_
        if (_matches(cls, "equipment_ptr_ptr", 252, 4)
                and _matches(equipment, "items_union", 36, 144)
                and _matches(equipment, "ids_union", 180, 36)
                and _matches(union, "items", 0, 144) and array._length_ == len(SLOTS)
                and _matches(item, "model_file_id", 0, 4)
                and _matches(item, "type", 4, 1)
                and _matches(item, "dye", 5, 3)
                and _matches(item, "value", 8, 4)
                and _matches(item, "interaction", 12, 4)):
            return "verified"
    except Exception:
        pass
    return "incompatible"


def _hands(living):
    return (_uint(getattr(living, "weapon_type", None), 16, 0),
            _uint(getattr(living, "weapon_item_id", None), 16),
            _uint(getattr(living, "weapon_item_type", None), 8),
            _uint(getattr(living, "offhand_item_id", None), 16),
            _uint(getattr(living, "offhand_item_type", None), 8))


def equipment_signal(living):
    """Private recheck hint only. The profile exporter never includes this value."""
    try:
        hands = _hands(living)
        if any(value is not None for value in hands):
            return (hash(tuple(-1 if n is None else n for n in hands)) & ((1 << 64) - 1)) or 1
    except Exception:
        pass
    return None


def _identity(living):
    # Called only for a PNJ already admitted by the provider. Require affirmative
    # evidence again before resolving a temporary item reference.
    if (_uint(living.login_number, 32, 0) != 0 or _uint(living.agent_model_type, 16) != 0x2000
            or getattr(living, "is_player", False) is not False
            or getattr(living, "is_npc", True) is not True):
        return None
    agent = _uint(living.agent_id, 32)
    model = _uint(living.player_number, 16)
    return (agent, model) if agent and model else None


def _item_model(api, ref, kind, slot):
    if not ref or kind not in _HAND_TYPES[slot] or api is None:
        return None
    try:
        item = api.PyItem(ref)
        # PyItem.item_id echoes the constructor argument even when lookup fails.
        # agent_item_id is populated only from the actual returned item.
        if (_uint(item.item_id, 32) == ref == _uint(item.agent_item_id, 32)
                and _uint(item.item_type.ToInt(), 8) == kind and _uint(item.equipped, 8)
                and item.is_inventory_item is False and item.is_storage_item is False
                and item.is_offered_in_trade is False):
            return _uint(item.model_file_id, 32)
    except Exception:
        pass
    return None


def _indexed(living, layout):
    if layout not in ("materialized", "verified"):
        return None
    equipment = living.equipment if layout == "verified" else vars(living).get("equipment")
    if equipment is None:
        return None
    items = equipment.items_union.items
    if layout == "materialized" and type(items) not in (list, tuple):
        return None
    if len(items) != len(SLOTS):
        return None
    # C2 named union fields alias element zero. Only the indexed table is useful.
    return tuple(_uint(getattr(item, "model_file_id", None), 32) for item in items)


def equipment_models(living, item_api=None):
    """Return all nine model_file_id values or None per unknown slot."""
    missing = dict.fromkeys(SLOTS)
    try:
        identity = _identity(living)
        if not identity:
            return missing
        hands = _hands(living)
        layout = equipment_layout(living)
        indexed = _indexed(living, layout)
        if indexed is not None:
            # Reject a torn change, including armor changes with stable hands.
            if indexed != _indexed(living, layout):
                return missing
            result = dict(zip(SLOTS, indexed))
        else:
            result = missing.copy()
            _, main, main_type, other, other_type = hands
            if main != other:
                result["weapon"] = _item_model(item_api, main, main_type, 0)
                result["offhand"] = _item_model(item_api, other, other_type, 1)
        if identity == _identity(living) and hands == _hands(living):
            return result
    except Exception:
        # A host exception may contain private values. Do not retain or log it.
        pass
    return missing
