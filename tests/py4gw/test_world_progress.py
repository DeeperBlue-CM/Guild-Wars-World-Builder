"""SYN-PROGRESS-01: quest log and story progress beside each span (ADR 0007), on invented data."""

import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace as NS

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
from WorldBuilder.gwwb_world import world_progress, world_share  # noqa: E402
from WorldBuilder.gwwb_world.reforged_events import ReforgedEvents  # noqa: E402
from WorldBuilder.gwwb_world.world_recorder import PROGRESS_CHECK_MS, WorldRecorder  # noqa: E402
from WorldBuilder.gwwb_world.world_reforged import ReforgedWorld  # noqa: E402
from WorldBuilder.gwwb_world.world_view import WorldView  # noqa: E402
from test_world_reforged import Host, party, skillbar_for  # noqa: E402
from test_world_view import FakeUI  # noqa: E402

SESSION = "0123456789abcdef0123456789abcdef"


def quest(quest_id, map_from=430, map_to=431, **extra):
    """An invented host QuestData entry, text fields included to prove they are dropped."""
    fields = dict(quest_id=quest_id, log_state=2, map_from=map_from, map_to=map_to, marker_x=120.5,
                  marker_y=-48.25, is_completed=False, is_primary=True, is_area_primary=False,
                  is_current_mission_quest=False, name="Invented quest name", npc="Invented NPC",
                  location="Invented place", description="Invented text", objectives="Invented goal")
    fields.update(extra)
    return NS(**fields)


class FakeQuest:
    def __init__(self, log, active=0):
        self.log, self.active = log, active

    def GetQuestLog(self):
        if isinstance(self.log, Exception):
            raise self.log
        return list(self.log)

    def GetActiveQuest(self):
        return self.active


class FakePlayer:
    def __init__(self, words=(5, 0, 1 << 31)):
        self.words = list(words)

    def GetMissionsCompleted(self):
        return list(self.words)

    def GetMissionsBonusCompleted(self):
        return [0] * len(self.words)

    def GetMissionsCompletedHM(self):
        return []

    def GetMissionsBonusCompletedHM(self):
        return []


class ReaderTests(unittest.TestCase):
    def test_reads_numbers_only_and_flags_quests_naming_this_map(self):
        reader = world_progress.HostProgress(FakeQuest([quest(9, map_from=1, map_to=2), quest(4)], active=4),
                                             FakePlayer())
        parts, read_ms = reader(431)
        self.assertGreaterEqual(read_ms, 0)
        self.assertEqual(parts["quest_log"], "read")
        self.assertEqual(parts["active"], 4)
        self.assertEqual([q["id"] for q in parts["quests"]], [4, 9])  # Sorted, whatever the host order.
        self.assertEqual([q["here"] for q in parts["quests"]], [True, False])
        self.assertEqual(parts["quests"][0]["marker"], [120.5, -48.25])
        self.assertEqual(parts["missions"], "read")
        self.assertEqual(parts["completed"], [5, 0, 1 << 31])
        self.assertIsNone(parts["completed_hm"])  # Empty from the host: unknown, not "none".
        data = world_progress.record(source="py4gw-reforged", session=SESSION, span=1, t_ms=0, map_id=431,
                                     parts=parts)
        self.assertNotIn(b"Invented", data)

    def test_unknown_is_never_an_empty_log(self):
        parts, _ = world_progress.HostProgress()(430)
        self.assertEqual((parts["quest_log"], parts["quests"], parts["missions"]), ("unavailable", None, "unavailable"))
        parts, _ = world_progress.HostProgress(FakeQuest(RuntimeError("private host text")), FakePlayer(()))(430)
        self.assertEqual((parts["quest_log"], parts["quests"], parts["active"]), ("error", None, None))
        self.assertEqual(parts["missions"], "unavailable")  # Every bitmap empty: the context was missing.
        parts, _ = world_progress.HostProgress(FakeQuest([]), None)(430)
        self.assertEqual((parts["quest_log"], parts["quests"], parts["active"]), ("read", [], None))
        broken = FakePlayer()
        broken.GetMissionsCompleted = lambda: [1, -2]
        parts, _ = world_progress.HostProgress(None, broken)(430)
        self.assertIsNone(parts["completed"])  # A malformed bitmap is dropped, not repaired.

    def test_invalid_host_values_become_unknown_fields(self):
        odd = quest(7, map_from=-1, map_to="x", marker_x=float("nan"), is_completed=1, log_state=None)
        parts, _ = world_progress.HostProgress(FakeQuest([odd, quest(0), NS()]), None)(430)
        self.assertEqual(len(parts["quests"]), 1)  # Entries without a valid id are left out.
        entry = parts["quests"][0]
        self.assertEqual((entry["map_from"], entry["map_to"], entry["marker"], entry["completed"], entry["state"]),
                         (None, None, None, None, None))
        self.assertFalse(entry["here"])

    def test_round_trip_index_and_conflicts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            parts, _ = world_progress.HostProgress(FakeQuest([quest(4)], 4), FakePlayer())(430)
            later = dict(parts, active=None)
            for t, value in ((0, parts), (6000, later)):
                world_progress.write(root, world_progress.record(
                    source="py4gw-reforged", session=SESSION, span=1, t_ms=t, map_id=430, parts=value))
            found, conflicts, skipped = world_progress.index(root)
            self.assertEqual([r["t_ms"] for r in found[(SESSION, 1)]], [0, 6000])
            self.assertEqual((conflicts, skipped), (0, 0))
            world_progress.write(root, world_progress.record(
                source="py4gw-reforged", session=SESSION, span=1, t_ms=0, map_id=430, parts=later))
            (root / "progress" / ("0" * 64 + ".json")).write_text("{}")
            found, conflicts, skipped = world_progress.index(root)
            self.assertNotIn((SESSION, 1), found)  # Two stories at one time: unknown.
            self.assertEqual((conflicts, skipped), (1, 1))

    def test_records_are_checked_field_by_field(self):
        good, _ = world_progress.HostProgress(FakeQuest([quest(4)], 4), FakePlayer())(430)
        for bad in (dict(good, quest_log="read", quests=None), dict(good, quest_log="error"),
                    dict(good, quests=good["quests"] * 2), dict(good, missions="unavailable"),
                    dict(good, completed=[-1]), dict(good, active=-3),
                    dict(good, quests=[dict(good["quests"][0], name="Invented")])):
            with self.assertRaises(ValueError, msg=bad):
                world_progress.record(source="py4gw-reforged", session=SESSION, span=1, t_ms=0, map_id=430,
                                      parts=bad)


def record_with_progress(home, reader, script):
    """Record with the host double; script(host, step) may change the quest log between samples."""
    host = Host()
    events = ReforgedEvents.from_host(host, host)
    world = ReforgedWorld(host, host, host, native_agent=host, skillbar=skillbar_for(host), party=party,
                          events=events, item_api=NS(PyItem=lambda i: NS(model_file_id=4242)), system=host,
                          utc=time.time, progress=reader)
    recorder = WorldRecorder(world, home, clock=lambda: host.t / 1000)
    try:
        recorder.start()
        for step in range(40):
            script(host, step)
            host.t += 500
            recorder.tick()
        here = recorder.state().get("quest_here")
        recorder.stop()
        while recorder.saving is not None:
            recorder.saving.result(timeout=10)
            recorder.tick()
        return Path(recorder.last_saved["path"]), dict(recorder.state(), quest_here=here)
    finally:
        recorder.close()


class RecorderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def records(self):
        found, _, _ = world_progress.index(self.home / "sessions" / "py4gw-reforged")
        return found

    def test_written_at_span_start_and_on_change_only(self):
        log = FakeQuest([quest(4)], active=4)
        reader = world_progress.HostProgress(log, FakePlayer())

        def script(host, step):
            if step == 20:
                log.log = [quest(4, is_completed=True), quest(12, map_from=430, map_to=430)]
            if step == 30:
                host.map_id = 431  # A new span: its progress is recorded again, unchanged or not.

        manifest, state = record_with_progress(self.home, reader, script)
        found = self.records()
        self.assertEqual(sorted(span for _, span in found), [1, 2])
        first = [r for (_, span), rs in found.items() if span == 1 for r in rs]
        self.assertEqual(len(first), 2, "unchanged reads must not add records")
        self.assertEqual(first[0]["t_ms"], 0)  # Read when the span opens.
        self.assertGreaterEqual(first[1]["t_ms"] - first[0]["t_ms"], PROGRESS_CHECK_MS)
        self.assertEqual([q["id"] for q in first[1]["quests"]], [4, 12])
        self.assertTrue(first[1]["quests"][0]["completed"])
        second = [r for (_, span), rs in found.items() if span == 2 for r in rs]
        self.assertEqual(second[0]["map_id"], 431)
        self.assertEqual(state["quest_records"], 3)
        self.assertEqual(state["quest_here"], 1)  # Ends on map 431: only quest 4 names it.
        self.assertEqual(state["quest_failed"], 0)
        session = json.loads(manifest.read_text())["session"]
        self.assertTrue(all(key[0] == session for key in found))

    def test_a_failing_reader_never_stops_the_recording(self):
        def broken(map_id):
            raise RuntimeError("private host text")

        manifest, state = record_with_progress(self.home, broken, lambda host, step: None)
        self.assertTrue(manifest.is_file())
        self.assertEqual(state["quest_records"], 0)
        self.assertGreaterEqual(state["quest_failed"], 1)
        self.assertEqual(self.records(), {})

    def test_technical_details_show_quest_counts(self):
        view = WorldView()
        view.show_details = view.show_technical = True
        ui = FakeUI()
        view.draw(ui, dict(source="py4gw-reforged", quest_records=3, quest_here=None, quest_slowest_ms=1.25,
                           quest_failed=2))
        self.assertIn("Quest context saved 3  ·  quests for this map —  ·  slowest read 1.2 ms", ui.lines)
        self.assertIn("[!] Quest context not saved 2 times. The recording is not affected.", ui.lines)
        ui = FakeUI()
        view.draw(ui, dict(source="synthetic"))
        self.assertNotIn("Quest context", ui.joined)  # A source without quests shows nothing.


class ShareConsentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.home = base / "GWWB"
        self.home.mkdir()
        self.folder = base / "Drive" / "tester"
        self.folder.mkdir(parents=True)

    def share(self):
        share = world_share.Share(self.home, clock=lambda: 0.0, wall=lambda: time.time() - 60)
        self.addCleanup(share.close)
        return share

    def drain(self, share):
        for _ in range(10):
            share.tick()
            if share.job is None:
                return
            share.job.result(timeout=10)
        share.tick()

    def shared(self, sub):
        return sorted(self.folder.rglob(f"{sub}/*.json"))

    def test_progress_files_are_shared_with_their_recording(self):
        share = self.share()
        share.check(str(self.folder))
        share.agree()
        reader = world_progress.HostProgress(FakeQuest([quest(4)], 4), FakePlayer())
        record_with_progress(self.home, reader, lambda host, step: None)
        share.kick()
        self.drain(share)
        self.assertEqual(len(self.shared("progress")), 1)
        self.assertEqual(len(self.shared("sessions")), 1)

    def test_an_older_agreement_stops_sharing_until_renewed(self):
        share = self.share()
        share.check(str(self.folder))
        share.agree()
        settings = json.loads((self.home / world_share.SETTINGS).read_text())
        settings["consent"] = 1  # Agreed before quests were shared.
        (self.home / world_share.SETTINGS).write_text(json.dumps(settings))
        share.close()
        record_with_progress(self.home, world_progress.HostProgress(FakeQuest([quest(4)])), lambda h, s: None)
        share = self.share()
        self.assertEqual(share.state()["share_mode"], "renew")
        self.drain(share)
        self.assertEqual(self.shared("sessions"), [], "nothing is sent under an outdated agreement")
        ui = FakeUI()
        view = WorldView()
        view.show_details = True
        view.draw(ui, dict(source="py4gw-reforged", **share.state()))
        self.assertIn("share_renew", ui.buttons)
        self.assertIn("quest log", ui.joined)
        share.renew()
        self.assertEqual(share.state()["share_mode"], "on")
        self.drain(share)
        self.assertEqual(self.shared("sessions"), [], "recordings saved before renewing stay private")
        record_with_progress(self.home, world_progress.HostProgress(FakeQuest([quest(5)])), lambda h, s: None)
        share.kick()
        self.drain(share)
        self.assertEqual(len(self.shared("sessions")), 1)
        self.assertEqual(json.loads((self.home / world_share.SETTINGS).read_text())["consent"],
                         world_share.CONSENT_VERSION)


if __name__ == "__main__":
    unittest.main()
