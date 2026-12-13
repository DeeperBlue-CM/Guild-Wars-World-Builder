"""Closed schema for one synthetic frame. Continuity belongs to the stream reader."""
from .agent_events import CAPACITY, IMPACTS, PRODUCED, SKILLS, TARGETED, UNITS, VALUES
from .profiles import FLAGS, INDIRECT, METRICS, PROFILE, _number, require, uint


def _fields(row, keys):
    require(type(row) is dict and row.keys() == keys and all(type(k) is str for k in row))


def _reference(value):
    return value is None or uint(value, 1)


def _entities(rows, now):
    require(type(rows) is list)
    visible = set()
    last = 0
    for item in rows:
        _fields(item, {"local_id", "model", "revision", "checked_ms", "change", "state"})
        key = item["local_id"]
        require(uint(key, last + 1) and _reference(item["model"]))
        visible.add(key)
        last = key
        revision, checked, change = item["revision"], item["checked_ms"], item["change"]
        require(uint(revision, 1) and uint(checked) and checked <= now)
        if item["model"] is None:
            require(change is not None and revision == 1)
        if change is not None:
            _fields(change, {"previous_check_ms", "values"})
            prior = change["previous_check_ms"]
            require(checked == now)
            require(prior is None if revision == 1 else uint(prior) and prior < now)
            _fields(change["values"], set(PROFILE))
            require(all(_reference(v) for v in change["values"].values()))

        state = item["state"]
        _fields(state, {*METRICS, *FLAGS, *INDIRECT, "plane", "owner", "allegiance", "casting_skill"})
        for field in METRICS:
            if field in ("x", "y") or state[field] is not None:
                require(_number(state[field]) is not None)
        for field in FLAGS + INDIRECT:
            require(state[field] is None or type(state[field]) is bool)
        require(state["plane"] is None or uint(state["plane"]))
        for field in ("owner", "allegiance", "casting_skill"):
            require(_reference(state[field]))
        require(state["casting_skill"] is None or state["casting"] is True)
    for item in rows:
        owner = item["state"]["owner"]
        require(owner is None or (owner != item["local_id"] and owner in visible))


def _ordered(rows, previous, now):
    require(type(rows) is list)
    lower = previous + 1
    for row in rows:
        require(type(row) is dict and uint(row.get("t_ms"), lower) and row["t_ms"] <= now)
        lower = row["t_ms"]  # Stable ties, including identical impacts.
        yield row


def _window(window, previous, now):
    _fields(window, {"events", "possibly_full", "unsupported", "competing_reader",
                     "source_sequence", "source_losses"})
    for key in ("possibly_full", "unsupported", "competing_reader"):
        require(type(window[key]) is bool)
    require(window["source_sequence"] is None and window["source_losses"] is None)
    events = window["events"]
    require(type(events) is list and len(events) <= CAPACITY)
    require(len(events) < CAPACITY or window["possibly_full"])
    for row in _ordered(events, previous, now):
        _fields(row, {"t_ms", "code", "actor", "recipient", "kind", "value", "unit", "magnitude"})
        code, actor, recipient = row["code"], row["actor"], row["recipient"]
        require(uint(code, 1) and code in PRODUCED)
        require(_reference(actor) and _reference(recipient))
        require(actor is not None or recipient is not None)
        if code in (6, 17, 40, 41, 60):
            require(actor is None)
        elif code not in IMPACTS and code not in TARGETED:
            require(recipient is None)

        kind = "skill" if code in SKILLS else VALUES.get(code)
        require(type(row["kind"]) is type(kind) and row["kind"] == kind)
        value = row["value"]
        if value is not None:
            require(kind is not None and uint(value))
            if kind in ("skill", "effect"):
                require(value > 0)
            if code == 16:
                require(value in (0, 1))
        unit = UNITS.get(code)
        require(type(row["unit"]) is type(unit) and row["unit"] == unit)
        magnitude = row["magnitude"]
        if magnitude is not None:
            require(unit is not None and _number(magnitude) is not None)
            if code == 32:
                require(magnitude <= 0)
            if code == 33:
                require(magnitude > 0)


def _interaction(row):
    require(uint(row.get("interaction"), 1))
    if "subject" in row:
        _fields(row, {"t_ms", "instance", "subject", "interaction", "gadget", "context",
                      "dialogue", "offered", "inferred"})
        require(uint(row["instance"], 1) and uint(row["subject"], 1))
        require(type(row["gadget"]) is bool)
        require(_reference(row["context"]) and _reference(row["dialogue"]))
        for field in ("offered", "inferred"):
            ids = row[field]
            require(type(ids) is list and all(uint(i, 1) for i in ids))
            require(ids == sorted(set(ids)))
        require(set(row["offered"]).isdisjoint(row["inferred"]))
    elif "sent" in row:
        _fields(row, {"t_ms", "interaction", "sent", "offered_natively"})
        require(uint(row["sent"], 1) and type(row["offered_natively"]) is bool)
    else:
        _fields(row, {"t_ms", "interaction", "response", "for_choice"})
        require(uint(row["response"], 1) and uint(row["for_choice"], 1))


def validate_frame(frame, previous_ms=-1):
    """Raise a constant ValueError on malformed evidence, never echo supplied data."""
    require(uint(previous_ms, -1))
    _fields(frame, {"t_ms", "entities", "window", "interactions", "quests"})
    now = frame["t_ms"]
    require(uint(now, previous_ms + 1))
    _entities(frame["entities"], now)
    _window(frame["window"], previous_ms, now)
    for row in _ordered(frame["interactions"], previous_ms, now):
        _interaction(row)
    states = {}
    for row in _ordered(frame["quests"], previous_ms, now):
        _fields(row, {"t_ms", "quest", "state"})
        quest, state = row["quest"], row["state"]
        require(uint(quest, 1) and type(state) is str and state in ("unknown", "active", "completed"))
        require(states.get(quest) != state)
        states[quest] = state
