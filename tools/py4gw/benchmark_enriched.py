"""SYN-ENRICHED-LOAD-v1. Two Hz synthetic input. No host, archive or UI.

The three byte counts measure compact JSON lines before any compression.
Only the final seek window is spooled to a temporary file. The reference
replay consumes the whole generator once, one frame at a time.
"""
import json
from hashlib import sha256
from tempfile import TemporaryFile
from time import perf_counter

from WorldBuilder.gwwb_world.agent_events import event_window
from WorldBuilder.gwwb_world.dialogue_evidence import Interactions, quest_state
from WorldBuilder.gwwb_world.profiles import ProfileBook, replay_frames, require, uint

FIXTURE = "SYN-ENRICHED-LOAD-v1"
PERIOD_MS = 500
WINDOW = 120


def _encode(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


class _Stream:
    def __init__(self):
        self.digest = sha256()
        self.size = self.rows = 0
        self.elapsed = 0.0

    def add(self, record, count, started):
        raw = _encode(record)
        self.rows += count
        self.size += len(raw)
        self.digest.update(raw)
        self.elapsed += perf_counter() - started
        return raw

    def report(self):
        return dict(rows=self.rows, bytes=self.size, sha256=self.digest.hexdigest())


def _seek(checkpoint, tail):
    """Rebuild the final state independently from a profile-only checkpoint."""
    profiles = json.loads(checkpoint)
    tail.seek(0)
    last = None
    for raw in tail:
        last = json.loads(raw)
        for item in last["entities"]:
            if item["change"] is not None:
                profiles[str(item["local_id"])] = item["change"]["values"]
    require(last is not None)
    entities = []
    for item in last["entities"]:
        item.pop("change")
        item["profile"] = profiles[str(item["local_id"])]
        entities.append(item)
    return dict(observed_ms=last["t_ms"], entities=entities)


def measure(ticks=7200, agents=100, *, on_frame=None):
    require(uint(ticks, 1) and uint(agents, 2))
    start = perf_counter()
    book = ProfileBook()
    dialog = Interactions()
    states, actions, contexts = _Stream(), _Stream(), _Stream()
    reads = revisions = 0
    cut = max(ticks - WINDOW, 0)
    checkpoint = None

    def frames(tail):
        nonlocal reads, revisions, checkpoint
        profiles = {}
        for tick in range(ticks):
            now = tick * PERIOD_MS
            if tick == cut:
                checkpoint = _encode(profiles)
            begin = perf_counter()
            weapon = 12 + (tick // 61) % 2

            def read_profile(key):
                nonlocal reads
                reads += 1
                return dict(primary=3, level=15, name_ref=45, weapon=weapon if key == 1 else 12)

            rows = [
                dict(native=key, login=0, npc=True, name_ready=True, model=41,
                     x=tick + key, y=key, z=None, plane=0, moving=True, vx=2, vy=0,
                     hp=0.8, max_hp=200, energy=0.5, max_energy=30, bleeding=(tick + key) % 10 == 0,
                     casting=False, weapon_signal=weapon if key == 1 else 12)
                for key in range(1, agents + 1)
            ]
            frame = book.observe(now, rows, read_profile)
            require(len(frame["entities"]) == agents)
            encoded = states.add(frame, agents, begin)
            if tick >= cut:
                tail.write(encoded)
            for item in frame["entities"]:
                if item["change"] is not None:
                    revisions += 1
                    profiles[item["local_id"]] = item["change"]["values"]

            # One cast and two coincident impacts per ten agents per tick.
            begin = perf_counter()
            refs = book.references()
            batch = []
            for key in range(1, agents, 10):
                batch.append(dict(t_ms=now, code=1, agent=key, target=key + 1, value=25))
                hit = dict(t_ms=now, code=30, agent=key + 1, target=key, magnitude=-0.1)
                batch.extend((hit, hit))
            window = event_window(batch, refs)
            require(len(window["events"]) == len(batch) and window["source_losses"] is None)
            actions.add(window, len(batch), begin)

            interactions = []
            if tick % 60 == 0:
                begin = perf_counter()
                subject = refs[1]
                offered = dialog.begin(1, subject, context=15, offered=[80], inferred=[81])
                scope = (1, subject, offered["interaction"])
                sent = dialog.sent(*scope, 80)
                answer = dialog.confirmed(*scope, 80, 16)
                require(sent is not None and answer is not None)
                contexts.add(dict(t_ms=now, offered=offered, sent=sent, answer=answer,
                                  quest=quest_state(5, 5, False)), 1, begin)
                interactions = [dict(t_ms=now, **item) for item in (offered, sent, answer)]
            if on_frame is not None:
                quests = [dict(t_ms=now, quest=5, state=quest_state(5, 5, False))] if not tick else []
                on_frame(dict(frame, window=window, interactions=interactions, quests=quests))
            yield frame

    with TemporaryFile() as tail:
        linear = replay_frames(frames(tail), (ticks - 1) * PERIOD_MS)
        before_seek = perf_counter()
        sought = _seek(checkpoint, tail)
        require(_encode(linear) == _encode(sought))
        seek_seconds = perf_counter() - before_seek

    evidence = dict(fixture=FIXTURE, ticks=ticks, agents=agents, period_ms=PERIOD_MS,
                    states=states.report(), events=actions.report(), interactions=contexts.report(),
                    reads=reads, revisions=revisions, seek_frames=ticks - cut,
                    checkpoint_bytes=len(checkpoint), state_sha256=sha256(_encode(linear)).hexdigest())
    elapsed = dict(states=states.elapsed, events=actions.elapsed, interactions=contexts.elapsed,
                   seek=seek_seconds, total=perf_counter() - start)
    return evidence, {key: round(value, 4) for key, value in elapsed.items()}


if __name__ == "__main__":
    first, timing = measure()
    second, repeat = measure()
    require(first == second)
    print(json.dumps(dict(**first, seconds=[timing, repeat], deterministic=True), sort_keys=True))
