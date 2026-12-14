"""Span-scoped track book for world sessions. No host dependency.

A track continues only while the same transient handle keeps the same kind
and model in consecutive samples of one span. Anything else opens a new track.
Identifiers are unique for the whole session and never reused.
"""
from .profiles import require, uint, valid_id
from .world_schema import KINDS, check_profile, check_state


class WorldBook:
    def __init__(self, recheck_ms=30_000):
        require(uint(recheck_ms, 1))
        self.recheck_ms = recheck_ms
        self.next_id = 1
        self.last_ms = -1
        self._active = {}

    def begin_span(self):
        """Forget every handle. Identity never survives a break."""
        self._active = {}
        self.last_ms = -1

    def references(self):
        """Transient handle to track id for the current span. Never serialize it."""
        return {key: track["id"] for key, track in self._active.items()}

    def observe(self, t_ms, rows):
        """rows: dicts with native, kind, model, signal, state and read_profile.

        state may contain owner and target as transient handles. They are
        resolved to track ids visible in the same sample, otherwise unknown.
        Publishes nothing on failure, so a failed sample can be retried or
        followed by a break.
        """
        require(uint(t_ms) and t_ms > self.last_ms)
        current, next_id, seen = {}, self.next_id, set()
        for row in rows:
            require(type(row) is dict)
            native = valid_id(row.get("native"))
            require(native is not None and native not in seen and row.get("kind") in KINDS)
            seen.add(native)
        selves = sum(row["kind"] == "self" for row in rows)
        require(selves <= 1)
        ordered = sorted(rows, key=lambda r: r["native"])
        for row in ordered:
            native, kind, model = row["native"], row["kind"], valid_id(row.get("model"))
            old = self._active.get(native)
            if old is None or old["kind"] != kind or old["model"] != model:
                old = dict(id=next_id, kind=kind, model=model, revision=0, checked_ms=None,
                           profile=None, signal=None)
                next_id += 1
            current[native] = dict(old)
        local = {native: track["id"] for native, track in current.items()}
        tracks = []
        for row in ordered:
            track = current[row["native"]]
            signal = row.get("signal")
            if (track["checked_ms"] is None or t_ms - track["checked_ms"] >= self.recheck_ms
                    or signal != track["signal"]):
                profile = row["read_profile"]()
                check_profile(track["kind"], profile)
                if profile != track["profile"]:
                    track["revision"] += 1
                    track["profile"] = profile
                track.update(checked_ms=t_ms, signal=signal)
            state = dict(row["state"])
            for field in ("owner", "target"):
                if field in state:
                    handle = valid_id(state[field])
                    resolved = local.get(handle) if handle is not None else None
                    state[field] = resolved if resolved != track["id"] else None
            check_state(track["kind"], state)
            tracks.append(dict(id=track["id"], kind=track["kind"], model=track["model"],
                               revision=track["revision"], checked_ms=track["checked_ms"],
                               profile=dict(track["profile"]), state=state))
        tracks.sort(key=lambda t: t["id"])
        self._active, self.next_id, self.last_ms = current, next_id, t_ms
        return tracks, local
