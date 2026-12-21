"""SYN-SHARE-01: tester-side sharing to a synced folder (ADR 0006), on invented sessions."""

import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
from WorldBuilder.gwwb_world import world_clock, world_share  # noqa: E402
from WorldBuilder.gwwb_world.reforged_events import ReforgedEvents  # noqa: E402
from WorldBuilder.gwwb_world.world_recorder import WorldRecorder  # noqa: E402
from WorldBuilder.gwwb_world.world_reforged import ReforgedWorld  # noqa: E402
from WorldBuilder.gwwb_world.world_store import load_session  # noqa: E402
from test_world_reforged import Host, party, skillbar_for  # noqa: E402
from types import SimpleNamespace as NS  # noqa: E402


class Clock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now


def record(home, steps=4):
    """One real sealed py4gw-reforged session from the host double. Returns its manifest path."""
    host = Host()
    events = ReforgedEvents.from_host(host, host)
    world = ReforgedWorld(host, host, host, native_agent=host, skillbar=skillbar_for(host), party=party,
                          events=events, item_api=NS(PyItem=lambda i: NS(model_file_id=4242)), system=host)
    recorder = WorldRecorder(world, home, clock=lambda: host.t / 1000)
    try:
        recorder.start()
        for _ in range(steps):
            host.t += 500
            recorder.tick()
        recorder.stop()
        while recorder.saving is not None:
            recorder.saving.result(timeout=10)
            recorder.tick()
        return Path(recorder.last_saved["path"])
    finally:
        recorder.close()


class ShareTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.home = base / "GWWB"
        self.home.mkdir()
        self.folder = base / "Drive" / "GWWB tester"
        self.folder.mkdir(parents=True)
        self.clock = Clock()
        self.wall = Clock(time.time() - 60)  # Agreement just before the recordings below.

    def share(self):
        share = world_share.Share(self.home, clock=self.clock, wall=self.wall)
        self.addCleanup(share.close)
        return share

    def drain(self, share):
        for _ in range(10):
            share.tick()
            if share.job is None:
                return
            share.job.result(timeout=10)
        share.tick()

    def dest(self, share):
        return self.folder / world_share.LAYOUT / share.settings["contributor"]

    def shared_files(self):
        return sorted(p.relative_to(self.folder).as_posix() for p in self.folder.rglob("*") if p.is_file())

    def agree(self, share):
        share.check(str(self.folder))
        self.assertEqual(share.state()["share_mode"], "checked")
        share.agree()
        self.assertEqual(share.state()["share_mode"], "on")

    def age(self, manifest, seconds):
        os.utime(manifest, (seconds, seconds))

    def test_off_until_the_tester_agrees(self):
        record(self.home)
        share = self.share()
        self.assertEqual(share.state()["share_mode"], "off")
        self.drain(share)
        share.check(str(self.folder))
        self.drain(share)
        self.assertEqual(self.shared_files(), [], "a check or an unanswered consent sent something")
        share.cancel()
        self.assertEqual(share.state()["share_mode"], "off")
        self.assertFalse((self.home / world_share.SETTINGS).exists())

    def test_folder_checks(self):
        cases = {"": "missing", "relative/path": "missing", str(self.folder / "absent"): "missing",
                 str(self.home): "inside", str(self.home / "sessions"): "inside", str(self.home.parent): "inside"}
        (self.home / "sessions").mkdir()
        for text, code in cases.items():
            with self.subTest(text=text):
                self.assertEqual(world_share.check_folder(text, self.home)[0], code)
        code, folder = world_share.check_folder(f'  "{self.folder}" ', self.home)
        self.assertEqual(code, "checked")
        self.assertEqual(folder, self.folder.resolve())
        self.assertEqual(list(self.folder.iterdir()), [], "the probe file was left behind")

    def test_only_recordings_saved_after_agreeing_are_copied_and_verified(self):
        before = record(self.home)
        self.age(before, self.wall.now - 3600)
        share = self.share()
        self.agree(share)
        self.wall.now += 10
        after = record(self.home)
        session = json.loads(after.read_bytes())["session"]
        _, utc = world_clock.read(lambda: self.wall.now + 30)
        stamp = world_clock.write(self.home / "sessions" / "py4gw-reforged", world_clock.record(
            source="py4gw-reforged", session=session, span=1, t_ms=0, status="system", utc=utc))
        self.drain(share)
        state = share.state()
        self.assertEqual((state["share_sent"], state["share_waiting"], state["share_error"]), (1, 0, ""))
        dest = self.dest(share)
        self.assertFalse((dest / "sessions" / before.name).exists())
        copied = dest / "sessions" / after.name
        self.assertEqual(copied.read_bytes(), after.read_bytes())
        self.assertEqual(load_session(copied)[0]["status"], "complete")
        self.assertEqual((dest / "clock" / stamp.name).read_bytes(), stamp.read_bytes())
        names = self.shared_files()
        self.assertTrue(all(n.startswith(f"{world_share.LAYOUT}/{share.settings['contributor']}/") for n in names))
        self.assertFalse(any(n.endswith((".key", "settings.json", "recorder.json", "share.json", ".part"))
                             for n in names))
        self.assertRegex(share.settings["contributor"], r"^[0-9a-f]{16}$")
        # A new widget start keeps the ledger and sends nothing twice.
        again = self.share()
        self.drain(again)
        self.assertEqual(self.shared_files(), names)
        self.assertEqual(again.state()["share_sent"], 1)

    def test_a_recording_started_before_agreeing_is_never_copied(self):
        share = self.share()
        self.agree(share)
        manifest = record(self.home)
        session = json.loads(manifest.read_bytes())["session"]
        _, utc = world_clock.read(lambda: self.wall.now - 600)
        started = world_clock.record(source="py4gw-reforged", session=session, span=1, t_ms=0, status="system",
                                     utc=utc)
        world_clock.write(self.home / "sessions" / "py4gw-reforged", started)
        self.drain(share)
        self.assertEqual(self.shared_files(), [])

    def test_an_unreachable_folder_keeps_the_recording_waiting(self):
        share = self.share()
        self.agree(share)
        hidden = self.folder.with_name("moved")
        self.folder.rename(hidden)
        self.folder.write_bytes(b"not a folder")  # Sync client offline: the path is now a file.
        record(self.home)
        self.drain(share)
        state = share.state()
        self.assertEqual((state["share_sent"], state["share_waiting"]), (0, 1))
        self.assertIn("not reachable", state["share_error"])
        self.folder.unlink()
        hidden.rename(self.folder)
        self.clock.now += world_share.RETRY_S
        self.drain(share)
        self.assertEqual((share.state()["share_sent"], share.state()["share_waiting"]), (1, 0))

    def test_recordings_saved_while_paused_are_never_sent(self):
        share = self.share()
        self.agree(share)
        share.pause()
        self.assertEqual(share.state()["share_mode"], "paused")
        self.wall.now += 5
        record(self.home)
        self.drain(share)
        self.assertEqual(self.shared_files(), [])
        self.wall.now += 5
        share.resume()
        self.drain(share)
        self.assertEqual(self.shared_files(), [])
        self.wall.now += 5
        later = record(self.home)
        share.kick()
        self.drain(share)
        self.assertTrue((self.dest(share) / "sessions" / later.name).exists())
        self.assertEqual(share.state()["share_sent"], 1)

    def test_withdraw_removes_only_files_this_computer_sent(self):
        share = self.share()
        self.agree(share)
        self.wall.now += 5
        record(self.home)
        self.drain(share)
        dest = self.dest(share)
        foreign = dest / "sessions" / "owner-note.txt"
        foreign.write_bytes(b"left by the owner")
        sent_files = share.state()["share_files"]
        self.assertGreater(sent_files, 1)
        share.withdraw()
        self.drain(share)
        self.assertEqual(self.shared_files(), [foreign.relative_to(self.folder).as_posix()])
        state = share.state()
        self.assertEqual((state["share_mode"], state["share_sent"]), ("paused", 0))
        self.assertIn(f"Removed {sent_files} shared files", state["share_message"])
        # Resuming never resends what was withdrawn.
        share.resume()
        share.kick()
        self.drain(share)
        self.assertEqual(self.shared_files(), [foreign.relative_to(self.folder).as_posix()])


class ShareViewTests(unittest.TestCase):
    def setUp(self):
        from WorldBuilder.gwwb_world.world_view import WorldView
        from test_world_view import FakeUI, idle_state
        self.view, self.FakeUI, self.idle = WorldView(), FakeUI, idle_state
        self.view.show_details = True

    def draw(self, click=None, typed=None, **share):
        ui = self.FakeUI(click=click, typed=typed)
        action = self.view.draw(ui, self.idle(**share))
        return ui, action

    def test_off_asks_for_a_folder_and_checks_it(self):
        ui, action = self.draw(click="share_check", typed="G:/My Drive/GWWB tester", share_mode="off")
        self.assertIn("share_folder", ui.inputs)
        self.assertTrue(any(line.startswith("Off. Your recordings stay on this computer") for line in ui.lines))
        self.assertEqual(action, ("share_check", "G:/My Drive/GWWB tester"))
        self.assertNotIn("share_agree", ui.buttons)

    def test_consent_lists_what_is_shared_before_agreeing(self):
        ui, action = self.draw(click="share_agree", share_mode="checked",
                               share_message=world_share.MESSAGES["checked"])
        text = ui.joined
        for words in ("no character, account or guild name", "no other player", "never sent", "UTC"):
            self.assertIn(words, text)
        self.assertEqual(action, ("share_agree", None))
        self.assertIn("share_cancel", ui.buttons)

    def test_withdraw_needs_a_second_click(self):
        state = dict(share_mode="on", share_sent=2, share_waiting=1, share_files=7, share_error="")
        ui, action = self.draw(click="share_withdraw", **state)
        self.assertIsNone(action)
        self.assertIn("On. Recordings shared 2  ·  waiting 1. Only recordings saved after you agreed are sent.",
                      ui.lines)
        ui, action = self.draw(**state)
        self.assertTrue(any("Delete the 7 files" in line for line in ui.lines))
        self.assertNotIn("share_pause", ui.buttons)
        ui, action = self.draw(click="share_withdraw_yes", **state)
        self.assertEqual(action, ("share_withdraw", None))
        ui, action = self.draw(**state)
        self.assertIn("share_pause", ui.buttons)

    def test_paused_and_unreachable_states(self):
        ui, _ = self.draw(share_mode="paused", share_sent=3)
        self.assertIn("share_resume", ui.buttons)
        self.assertTrue(any("saved while paused are never sent" in line for line in ui.lines))
        ui, _ = self.draw(share_mode="on", share_sent=0, share_waiting=2,
                          share_error=world_share.MESSAGES["unreachable"])
        self.assertTrue(any(line.startswith("[!] The shared folder is not reachable") for line in ui.lines))

    def test_no_share_section_without_the_share_module(self):
        ui, _ = self.draw()
        self.assertNotIn("share_folder", ui.inputs)
        self.assertNotIn("Share recordings", ui.lines)


if __name__ == "__main__":
    unittest.main()
