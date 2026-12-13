"""SYN-ENRICHED-D-v1. In-memory, trusted synthetic outputs only. No file importer."""
from copy import deepcopy
from hashlib import sha256
import json

from .agent_events import event_window
from .dialogue_evidence import Interactions, quest_state
from .profiles import ProfileBook, replay_frames, require, uint

FIXTURE = "SYN-ENRICHED-D-v1"


def demo():
    book = ProfileBook()
    profile = dict(primary=3, secondary=7, level=15, weapon=12, chest=18)
    actor = dict(npc=True, login=0, native=72100, x=2, y=4, model=41, plane=0,
                 hp=0.9, max_hp=150, energy=0.5, max_energy=30, hp_regen=0.0, energy_regen=0.1,
                 bleeding=False, casting=False, weapon_signal=12, name_ready=False)
    ally = dict(actor, native=72101, x=8, owner=72100, name_ready=True)
    visible = [actor, ally]

    def read(key):
        if key == 72100:
            return profile
        return dict(primary=3, level=15, weapon=12, name_ref=45)

    frames = [book.observe(0, visible, read)]
    events = event_window([
        dict(t_ms=100, code=1, agent=72100, target=72101, value=25),
        dict(t_ms=250, code=30, agent=72101, target=72100, magnitude=-0.1),
        dict(t_ms=250, code=30, agent=72101, target=72100, magnitude=-0.1),
        dict(t_ms=310, code=4, agent=72100, value=25),
    ], book.references())
    profile["name_ref"] = 45
    actor["name_ready"] = True
    ally.update(hp=0.7, bleeding=True)
    frames.append(book.observe(500, visible, read))
    actor.update(weapon_signal=15)
    profile["weapon"] = 15
    frames.append(book.observe(1000, visible, read))
    frames.append(book.observe(1500, [], read))

    log = Interactions()
    first = log.begin(1, 1, context=15, offered=[80], inferred=[81])
    scope = (1, 1, first["interaction"])
    interactions = [
        dict(t_ms=500, **first),
        dict(t_ms=650, **log.sent(*scope, 80)),
        dict(t_ms=900, **log.confirmed(*scope, 80, 16)),
        dict(t_ms=1100, **log.begin(1, 3, gadget=True)),
    ]
    quests = [dict(t_ms=0, quest=5, state=quest_state(5, 5, False)),
              dict(t_ms=1000, quest=5, state=quest_state(5, 8, False))]
    return dict(fixture=FIXTURE, source="synthetic", version=1, frames=frames,
                interactions=interactions, quests=quests, window=events)


def replay(data, t_ms):
    """Project trusted simulator output. Preserve ties in input order within each stream."""
    require(uint(t_ms) and data["source"] == "synthetic" and data["fixture"] == FIXTURE
            and type(data["version"]) is int and data["version"] == 1)
    result = replay_frames(data["frames"], t_ms)
    for stream, rows in (("events", data["window"]["events"]), ("interactions", data["interactions"]),
                         ("quests", data["quests"])):
        result[stream] = [deepcopy(row) for row in rows if row["t_ms"] <= t_ms]
    return result


if __name__ == "__main__":
    data = demo()
    for instant in (0, 250, 500, 650, 900, 1000, 1100, 1500):
        snapshot = replay(data, instant)
        raw = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        print(instant, len(snapshot["entities"]), len(snapshot["events"]), sha256(raw).hexdigest())
