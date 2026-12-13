"""Read-only PyRawAgentEvent snapshots or cooperative batches. No game imports."""
from dataclasses import dataclass
from math import isfinite

from .agent_events import CAPACITY, PRODUCED, event_window
from .profiles import uint


@dataclass(frozen=True, repr=False)
class EventBatch:
    """Already supplied rows in source order, scoped to one capture interval.

    origin_ms is the visit start on the same tick clock as raw timestamps.
    Rows are PyRawAgentEvent objects or copies in their six-field as_tuple order.
    Any upstream capacity warning survives further filtering here.
    """
    origin_ms: int
    events: tuple | list
    competing_reader: bool = False
    possibly_full: bool = False


def _u32(value):
    return type(value) is int and 0 <= value < 2**32


def _fields(raw):
    if type(raw) is tuple:
        fields = raw
    elif callable(getattr(raw, "as_tuple", None)):
        fields = raw.as_tuple()
    else:
        fields = (raw.timestamp, raw.event_type, raw.agent_id, raw.value,
                  raw.target_id, raw.float_value)
    if type(fields) is not tuple or len(fields) != 6:
        raise ValueError
    tick, code, agent, value, target, magnitude = fields
    if not (uint(tick) and all(map(_u32, (code, agent, value, target))) and code
            and type(magnitude) in (float, int) and isfinite(magnitude)):
        raise ValueError
    return fields


def _convert(batch, previous_ms, now, local):
    # Apply the source capacity before privacy filtering. Never fill unused
    # slots with older events or deduplicate identical impacts.
    rows = []
    lower = previous_ms + 1
    unsupported = False
    for raw in batch.events[-CAPACITY:]:
        tick, code, agent, value, target, magnitude = _fields(raw)
        elapsed = tick - batch.origin_ms
        if not lower <= elapsed <= now:
            raise ValueError
        lower = elapsed
        if code not in PRODUCED:
            unsupported = True
            continue
        # A nonzero unapproved endpoint may be a player or a recycled handle.
        # A source zero simply denotes a missing role, never a local identity.
        if (agent and agent not in local) or (target and target not in local):
            continue
        rows.append(dict(t_ms=elapsed, code=code, agent=agent, target=target,
                         value=value, magnitude=magnitude))
    window = event_window(rows, local, competing_reader=batch.competing_reader)
    window["possibly_full"] = batch.possibly_full or len(batch.events) >= CAPACITY
    window["unsupported"] = unsupported
    return window


class ReforgedEvents:
    """supplier(previous_ms, now) returns one disjoint EventBatch, never a snapshot.

    The caller owns the per-visit allowlist of stable native PNJ handles mapped
    to local identifiers. Neither this map nor raw observations are retained.
    """
    def __init__(self, supplier=None):
        self._supplier = supplier
        self._host = None
        self.begin()

    @classmethod
    def from_host(cls, queue, system):
        """Only begin() establishes a visit. Never install, enable or empty a listener."""
        instance = cls()
        instance._host = (queue, system)
        return instance

    def begin(self):
        self._origin = None
        self._tick = None
        self._last = -1
        self._warnings = set()
        self.diagnostic = ("Actions désactivées · aucun fournisseur coopératif."
                           if self._supplier is None else "Actions · lot coopératif en attente.")
        if self._host is not None:
            self._origin = self._clock()
            if self._origin is not None:
                self.diagnostic = "Actions · lecture seule en attente."

    def _clock(self):
        try:
            tick = self._host[1].get_tick_count64()
            if uint(tick) and (self._tick is None or tick >= self._tick):
                self._tick = tick
                return tick
        except Exception:
            pass
        # A changed or unavailable clock cannot be re-anchored mid-visit.
        self._origin = None
        self.diagnostic = "Actions indisponibles · horloge absente ou instable."
        return None

    def elapsed_ms(self):
        """Only already closed source milliseconds belong in a v4 frame."""
        if self._host is None or self._origin is None:
            return None
        tick = self._clock()
        return None if tick is None else max(0, tick - self._origin - 1)

    def _snapshot(self, previous, now, empty):
        closed = self.elapsed_ms()
        if closed is None:
            return None
        queue = self._host[0]
        if (queue is None or not callable(getattr(queue, "is_enabled", None))
                or queue.is_enabled() is not True or not callable(getattr(queue, "peek_events", None))):
            self.diagnostic = "Actions indisponibles · file absente ou inactive."
            return None
        if closed != now:
            self._warnings.add("horloges décalées")
        # Never backdate a row to fit the visit clock. The initial tick is
        # ambiguous even at elapsed time zero, as it can predate begin().
        lower = self._origin + max(0, previous)
        upper = self._origin + min(closed, now)
        snapshot = queue.peek_events()
        if type(snapshot) not in (list, tuple):
            raise ValueError
        empty["possibly_full"] = len(snapshot) >= CAPACITY
        filtered = []
        prior = -1
        for raw in snapshot[-CAPACITY:]:
            fields = _fields(raw)
            tick = fields[0]
            if tick > self._tick:
                self._warnings.add("horodatage instable")
                raise ValueError
            if lower < tick <= upper:
                # A stale inverted pair can remain in many shared snapshots.
                # Reject only the interval whose own order is uncertain.
                if tick < prior:
                    self._warnings.add("horodatage instable")
                    raise ValueError
                prior = tick
                filtered.append(fields)
        return EventBatch(self._origin, filtered, possibly_full=empty["possibly_full"])

    def capture(self, previous_ms, t_ms, local):
        if self._supplier is None and self._host is None:
            return event_window([], {})
        if not (uint(previous_ms, -1) and previous_ms == self._last and uint(t_ms, previous_ms + 1)):
            self.diagnostic = "Actions indisponibles · intervalle incohérent."
            return event_window([], {})
        self._last = t_ms
        empty = event_window([], {})
        try:
            if not (type(local) is dict and all(_u32(k) and k and uint(v, 1)
                                                 for k, v in local.items())
                    and len(set(local.values())) == len(local)):
                raise ValueError
            if self._host is None:
                batch = self._supplier(previous_ms, t_ms)
            else:
                batch = self._snapshot(previous_ms, t_ms, empty)
                if batch is None:
                    return empty
            if not (type(batch) is EventBatch and type(batch.events) in (list, tuple)
                    and type(batch.possibly_full) is bool and type(batch.competing_reader) is bool
                    and uint(batch.origin_ms) and uint(batch.origin_ms + t_ms)):
                raise ValueError
            empty["possibly_full"] = batch.possibly_full or len(batch.events) >= CAPACITY
            empty["competing_reader"] = batch.competing_reader
            if self._origin is not None and batch.origin_ms != self._origin:
                raise ValueError
            window = _convert(batch, previous_ms, t_ms, local)
        except Exception:
            # A supplier or binding exception can contain private raw records.
            self.diagnostic = "Actions indisponibles · lot rejeté, pertes possibles."
            if self._warnings:
                self.diagnostic += " " + ", ".join(sorted(self._warnings))
            return empty
        self._origin = batch.origin_ms
        if window["possibly_full"]:
            self._warnings.add("saturation possible")
        if window["unsupported"]:
            self._warnings.add("type inconnu")
        if window["competing_reader"]:
            self._warnings.add("lecteur concurrent")
        route = "Actions coopératives" if self._host is None else "Actions en lecture seule · concurrence inconnue"
        self.diagnostic = " · ".join([route, "pertes possibles", *sorted(self._warnings)])
        return window
