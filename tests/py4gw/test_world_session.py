"""SYN-WORLD-01. One Start Recording spans all populations and two maps."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
from WorldBuilder.gwwb_world.world_delta import SessionCodec  # noqa: E402
from WorldBuilder.gwwb_world.world_recorder import WorldRecorder  # noqa: E402
from WorldBuilder.gwwb_world.world_store import (SessionJournal, canonical, list_sessions,  # noqa: E402
                                                 load_session, read_session, recover)
from WorldBuilder.gwwb_world.world_synthetic import SyntheticWorld  # noqa: E402


class Clock:
    def __init__(self):
        self.ms = 0

    def seconds(self):
        return self.ms / 1000

    def elapsed(self):
        return self.ms


def record(home, until=5000, step=500, *, failures=(), gaps=(), stop=True):
    clock = Clock()
    world = SyntheticWorld(clock.elapsed)
    world.failures = set(failures)
    recorder = WorldRecorder(world, home, clock=clock.seconds)
    recorder.start()
    t = 0
    while t < until:
        t += step
        if t in gaps:
            continue
        clock.ms = t
        recorder.tick()
    if stop:
        recorder.stop()
        while recorder.saving is not None:
            recorder.saving.result(timeout=10)
            recorder.tick()
    return recorder, world


def frames(rows):
    return [r for r in rows if r.get("row") not in ("span", "break")]


class WorldSessionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def saved(self, recorder):
        self.assertIsNotNone(recorder.last_saved, recorder.message)
        return load_session(recorder.last_saved["path"], allow_partial=True)

    def test_one_session_spans_maps_and_populations(self):
        recorder, world = record(self.home)
        record_, rows = self.saved(recorder)
        recorder.close()
        self.assertEqual(record_["status"], "complete")
        spans = record_["summary"]["spans"]
        self.assertEqual([(s["map_id"], s["end"]) for s in spans], [(7, "loading"), (8, "stop")])
        kinds = {t["kind"] for f in frames(rows) for t in f["tracks"]}
        self.assertEqual(kinds, {"self", "ally", "npc_minipet", "enemy", "spirit_pet", "gadget", "item"})
        roles = {t["profile"]["role"] for f in frames(rows) for t in f["tracks"] if t["kind"] == "ally"}
        self.assertEqual(roles, {"hero", "henchman"})
        self.assertGreater(world.excluded, 0)
        # The unrelated player never becomes a track: four allies max would include it.
        for f in frames(rows):
            self.assertLessEqual(sum(t["kind"] == "ally" for t in f["tracks"]), 2)
            self.assertLessEqual(sum(t["kind"] == "self" for t in f["tracks"]), 1)

    def test_identity_never_crosses_a_break(self):
        recorder, _ = record(self.home)
        _, rows = self.saved(recorder)
        recorder.close()
        by_span = {}
        for f in frames(rows):
            by_span.setdefault(f["span"], set()).update(t["id"] for t in f["tracks"])
        self.assertFalse(by_span[1] & by_span[2])
        selves = {t["id"] for f in frames(rows) for t in f["tracks"] if t["kind"] == "self"}
        self.assertEqual(len(selves), 2)

    def test_unknowns_ties_and_departures(self):
        recorder, _ = record(self.home)
        _, rows = self.saved(recorder)
        recorder.close()
        scenes = {f["t_ms"]: f for f in frames(rows)}
        hero = [t for t in scenes[1500]["tracks"] if t["kind"] == "ally" and t["profile"]["role"] == "hero"][0]
        self.assertIsNone(hero["state"]["hp"])
        damage = [e for e in scenes[1500]["events"] if e["code"] == 30]
        self.assertEqual(len(damage), 2)
        self.assertEqual(damage[0], damage[1])
        interrupted = [e for e in scenes[1500]["events"] if e["code"] == 6]
        self.assertEqual(len(interrupted), 1)
        self.assertIsNone(interrupted[0]["actor"])
        left = [f for f in frames(rows) if f["left"]]
        self.assertTrue(left)
        selfs = [t for t in scenes[1000]["tracks"] if t["kind"] == "self"][0]
        self.assertIsNotNone(selfs["state"]["target"])
        selfs = [t for t in scenes[2000]["tracks"] if t["kind"] == "self"][0]
        self.assertIsNone(selfs["state"]["target"])
        pet = [t for t in scenes[1000]["tracks"] if t["kind"] == "spirit_pet"][0]
        self.assertEqual(pet["state"]["owner"], selfs["id"] if False else
                         [t for t in scenes[1000]["tracks"] if t["kind"] == "self"][0]["id"])

    def test_gap_breaks_span_without_interpolation(self):
        recorder, _ = record(self.home, gaps={1000, 1500, 2000})
        record_, rows = self.saved(recorder)
        recorder.close()
        ends = [s["end"] for s in record_["summary"]["spans"]]
        self.assertIn("gap", ends)
        gap = [r for r in rows if r.get("row") == "break" and r["reason"] == "gap"][0]
        nxt = [r for r in rows if r.get("row") == "span" and r["t_ms"] >= gap["t_ms"]][0]
        self.assertEqual(nxt["t_ms"], gap["t_ms"])

    def test_source_error_breaks_then_recovers(self):
        recorder, _ = record(self.home, failures={1500})
        record_, _ = self.saved(recorder)
        recorder.close()
        self.assertIn("source_error", [s["end"] for s in record_["summary"]["spans"]])
        self.assertEqual(record_["status"], "complete")

    def test_long_session_rotates_segments(self):
        clock = Clock()
        world = SyntheticWorld(clock.elapsed)
        recorder = WorldRecorder(world, self.home, clock=clock.seconds, sync=False)
        journal_budget = []
        recorder.start()
        import WorldBuilder.gwwb_world.world_store as store
        original = store.MAX_BYTES
        store.MAX_BYTES = 8_000
        try:
            for t in range(500, 5100, 500):
                clock.ms = t
                recorder.tick()
            recorder.stop()
            while recorder.saving is not None:
                recorder.saving.result(timeout=10)
                recorder.tick()
        finally:
            store.MAX_BYTES = original
        journal_budget.append(recorder.last_saved)
        record_, rows = self.saved(recorder)
        recorder.close()
        self.assertGreater(len(record_["segments"]), 1)
        self.assertEqual(record_["summary"]["frames"], len(frames(rows)))

    def test_canonical_minimal_rows_only(self):
        recorder, _ = record(self.home, until=1500)
        path = recorder.last_saved["path"]
        recorder.close()
        data = path.read_bytes()
        manifest = json.loads(data)
        segment = path.parent / (manifest["segments"][0] + ".gws")
        raw = json.loads(segment.read_bytes())
        # An unchanged value written as a change must be rejected.
        frame = [r for r in raw["rows"] if r["row"] == "frame"][1]
        bogus = dict(frame, changes=[dict(id=frame.get("changes", [{"id": 1}])[0]["id"], state={})])
        codec = SessionCodec()
        with self.assertRaises(ValueError):
            for row in raw["rows"]:
                codec.decode(bogus if row is frame else row)

    def test_tampered_manifest_and_missing_segment_fail(self):
        recorder, _ = record(self.home, until=1500)
        path = recorder.last_saved["path"]
        recorder.close()
        data = path.read_bytes()
        with self.assertRaises(ValueError):
            read_session(data.replace(b'"frames":', b'"frames":1'), path.parent)
        manifest = json.loads(data)
        (path.parent / (manifest["segments"][0] + ".gws")).unlink()
        with self.assertRaises(ValueError):
            read_session(data, path.parent)

    def test_interrupted_journal_recovers_partial(self):
        recorder, _ = record(self.home, until=2000, stop=False)
        # Simulate a crash: wait for the disk, then drop the recorder without sealing.
        recorder.writer.barrier()
        journal = recorder.journal.path
        recorder.journal.close()
        recorder.pool.shutdown(wait=True)
        recorder._guard.close()
        with journal.open("ab") as stream:
            stream.write(b'["torn')
        root = self.home / "sessions" / "synthetic"
        recovered, damaged = recover(root, "synthetic")
        self.assertEqual((recovered, damaged), (1, 1))
        partial = list(root.glob("partial/*.json"))
        self.assertEqual(len(partial), 1)
        record_, rows = load_session(partial[0], allow_partial=True)
        self.assertEqual(record_["status"], "partial")
        self.assertIsNone(record_["summary"]["spans"][-1]["end"])
        self.assertTrue(list((root / "journal").glob("*.damaged")))
        self.assertEqual(list_sessions(root)[0]["status"], "partial")

    def test_queue_saturation_stops_as_partial(self):
        import threading
        import WorldBuilder.gwwb_world.world_recorder as module
        clock = Clock()
        recorder = WorldRecorder(SyntheticWorld(clock.elapsed), self.home, clock=clock.seconds)
        gate = threading.Event()
        original = module.MAX_PENDING_ROWS
        module.MAX_PENDING_ROWS = 4
        try:
            recorder.start()
            append = recorder.journal.append
            recorder.journal.append = lambda rows, sync=True: (gate.wait(10), append(rows, sync))[1]
            for t in range(500, 3000, 500):
                clock.ms = t
                recorder.tick()
            self.assertFalse(recorder.recording)
            gate.set()
            while recorder.saving is not None:
                recorder.saving.result(timeout=10)
                recorder.tick()
        finally:
            module.MAX_PENDING_ROWS = original
            gate.set()
        self.assertTrue(recorder.error)
        self.assertIn("queue", recorder.message)
        recorder.close()

    def test_empty_stop_keeps_nothing(self):
        clock = Clock()
        clock.ms = 3100  # Loading screen: nothing observable.
        world = SyntheticWorld(clock.elapsed)
        recorder = WorldRecorder(world, self.home, clock=clock.seconds)
        recorder.start()
        recorder.stop()
        while recorder.saving is not None:
            recorder.saving.result(timeout=10)
            recorder.tick()
        self.assertIsNone(recorder.last_saved)
        self.assertEqual(list_sessions(self.home / "sessions" / "synthetic"), [])
        recorder.close()

    def test_second_recorder_waits_then_takes_over(self):
        from WorldBuilder.gwwb_world.world_recorder import BUSY_MESSAGE, LOCK_RETRY_S
        clock = Clock()
        first = WorldRecorder(SyntheticWorld(clock.elapsed), self.home, clock=clock.seconds)
        second = WorldRecorder(SyntheticWorld(clock.elapsed), self.home, clock=clock.seconds)
        self.assertTrue(first.locked)
        self.assertFalse(second.locked)
        state = second.state()
        self.assertTrue(state["busy"])
        self.assertFalse(state["error"])
        self.assertFalse(state["recording"])
        self.assertEqual(state["message"], BUSY_MESSAGE)
        self.assertFalse(second.start())
        self.assertFalse(second.recording)
        first.close()
        second.tick()  # Before the retry delay: still waiting.
        self.assertFalse(second.locked)
        clock.ms += int(LOCK_RETRY_S * 1000)
        second.tick()
        self.assertTrue(second.locked)
        self.assertFalse(second.state()["busy"])
        self.assertEqual(second.message, "")
        self.assertTrue(second.start())
        second.close()

    def test_waiting_recorder_never_touches_the_journal(self):
        clock = Clock()
        first = WorldRecorder(SyntheticWorld(clock.elapsed), self.home, clock=clock.seconds)
        first.start()
        clock.ms += 1000
        first.tick()
        journal = sorted((self.home / "sessions" / "synthetic" / "journal").iterdir())
        second = WorldRecorder(SyntheticWorld(clock.elapsed), self.home, clock=clock.seconds)
        self.assertEqual(second.recovered, 0)
        self.assertEqual(sorted((self.home / "sessions" / "synthetic" / "journal").iterdir()), journal)
        second.close()
        first.stop()
        while first.saving is not None:
            first.saving.result(timeout=10)
            first.tick()
        self.assertEqual(first.last_saved["status"], "complete")
        first.close()

    def test_replay_twice_is_deterministic(self):
        recorder, _ = record(self.home)
        path = recorder.last_saved["path"]
        recorder.close()
        first = canonical(load_session(path)[1])
        second = canonical(load_session(path)[1])
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
