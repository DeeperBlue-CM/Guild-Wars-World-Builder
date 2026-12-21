"""SYN-WORLD-APP-01: World Recorder lifecycle, source choice, legacy notebook and widget entry."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

FOLDER = Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"
sys.path.insert(0, str(FOLDER))
from gwwb_world.world_app import PREFERENCES, WorldApp  # noqa: E402
from gwwb_world.world_synthetic import SyntheticWorld  # noqa: E402
from gwwb_world.world_view import status  # noqa: E402
from test_world_view import FakeUI  # noqa: E402


class LiveDouble(SyntheticWorld):
    """Stands in for the Reforged source: same rows, live source name."""
    source = "py4gw-reforged"


def live(home):
    start = time.monotonic()
    return LiveDouble(lambda: int((time.monotonic() - start) * 1000), restart_on_session=True)


def no_host(home):
    raise ImportError("Py4GWCoreLib")


class Legacy:
    def __init__(self, home):
        self.home = home
        self.actions = []
        self.snapshot = {}
        self.updates = self.draws = self.closes = 0
        self.fail_close = False
        self.controller = self

    def update(self):
        self.updates += 1

    def draw(self, ui):
        self.draws += 1

    def close(self):
        self.closes += 1
        if self.fail_close:
            raise ValueError("PRIVATE_SEED disk full")

    def _notice(self, message, error):
        self.message, self.error = message, error

    def state(self):
        return dict(error=self.error, message=self.message)


def until(app, condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("timeout")
        app.update()
        time.sleep(0.02)


class WorldAppTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "GWWB"

    def app(self, **kwargs):
        kwargs.setdefault("live_factory", live)
        app = WorldApp(self.home, **kwargs)
        self.addCleanup(app.close)
        return app

    def test_live_is_default_and_nothing_records_before_start(self):
        app = self.app()
        self.assertEqual(app.snapshot["source"], "py4gw-reforged")
        self.assertTrue(app.snapshot["live_available"])
        for _ in range(3):
            app.update()
        self.assertFalse(app.snapshot["recording"])
        self.assertFalse(list((self.home / "sessions").rglob("*.gws")))

    def test_outside_host_falls_back_to_simulation_and_says_so(self):
        app = self.app(live_factory=no_host)
        self.assertEqual(app.snapshot["source"], "synthetic")
        self.assertFalse(app.snapshot["live_available"])
        self.assertIn("Py4GW is not available", app.snapshot["message"])
        self.assertNotIn("Py4GWCoreLib", app.snapshot["message"])

    def test_simulation_choice_persists_and_live_restores(self):
        app = self.app()
        app.actions.append("simulation")
        app.update()
        self.assertEqual(app.snapshot["source"], "synthetic")
        self.assertEqual(json.loads((self.home / PREFERENCES).read_text()), {"mode": "simulation"})
        app.close()
        reopened = self.app()
        self.assertEqual(reopened.snapshot["source"], "synthetic")
        reopened.actions.append("live")
        reopened.update()
        self.assertEqual(reopened.snapshot["source"], "py4gw-reforged")

    def test_damaged_preferences_mean_live(self):
        self.home.mkdir(parents=True)
        for raw in (b"{", b'{"mode": "remote"}', b"[1]", b"\xff\xfe"):
            (self.home / PREFERENCES).write_bytes(raw)
            app = WorldApp(self.home, live_factory=live)
            try:
                self.assertEqual(app.snapshot["source"], "py4gw-reforged", raw)
            finally:
                app.close()

    def test_record_switch_refused_and_save(self):
        app = self.app()
        app.actions.append("start")
        app.update()
        self.assertTrue(app.snapshot["recording"])
        app.actions.append("simulation")
        app.update()
        self.assertEqual(app.snapshot["source"], "py4gw-reforged")
        self.assertTrue(app.snapshot["recording"])
        until(app, lambda: app.snapshot["frames"] >= 2)
        self.assertTrue(app.snapshot["sampled"])
        app.actions.append("stop")
        app.update()
        until(app, lambda: not app.snapshot["saving"])
        self.assertFalse(app.snapshot["error"], app.snapshot["message"])
        self.assertEqual(app.snapshot["sessions"], 1)
        self.assertFalse(app.snapshot["sampled"])
        manifest, = (self.home / "sessions" / "py4gw-reforged" / "saved").rglob("*.json")
        self.assertEqual(json.loads(manifest.read_bytes())["status"], "complete")

    def test_close_while_recording_keeps_partial(self):
        app = WorldApp(self.home, live_factory=live)
        app.actions.append("start")
        until(app, lambda: app.snapshot["frames"] >= 1)
        app.close()
        reopened = self.app()
        self.assertEqual(reopened.snapshot["sessions"], 1)
        self.assertEqual(reopened.snapshot["damaged"], 0)

    def test_second_window_waits_without_breaking_the_first(self):
        first = self.app()
        second = self.app()
        self.assertTrue(second.snapshot["busy"])
        self.assertFalse(second.snapshot["error"])
        self.assertIn("Another GWWB recorder", second.snapshot["message"])
        self.assertEqual(status(second.snapshot)[0], "busy")
        second.actions.append("start")
        second.update()
        self.assertFalse(second.snapshot["recording"])
        first.actions.append("start")
        first.update()
        self.assertTrue(first.snapshot["recording"])
        first.close()
        # The waiting window takes over on its own: no restart needed.
        second.actions.append("start")
        second.update()
        self.assertTrue(second.snapshot["recording"])
        self.assertFalse(second.snapshot["busy"])
        second.close()

    def record_once(self, app):
        app.actions.append("start")
        until(app, lambda: app.snapshot["frames"] >= 2)
        app.actions.append("stop")
        until(app, lambda: not app.snapshot["saving"] and not app.snapshot["recording"])

    def test_share_flow_copies_a_new_recording_after_agreement(self):
        # SYN-SHARE-01 through the app: check, agree, record, save, copied in the background.
        folder = self.home.parent / "Drive" / "tester"
        folder.mkdir(parents=True)
        app = self.app()
        self.assertEqual(app.snapshot["share_mode"], "off")
        app.actions.append(("share_check", str(folder)))
        app.update()
        self.assertEqual(app.snapshot["share_mode"], "checked")
        app.actions.append(("share_agree", None))
        app.update()
        self.assertEqual(app.snapshot["share_mode"], "on")
        app.actions.append("start")
        app.update()
        until(app, lambda: app.snapshot["frames"] >= 2)
        app.actions.append("stop")
        app.update()
        until(app, lambda: not app.snapshot["saving"] and app.snapshot["share_sent"] == 1)
        manifest, = (self.home / "sessions" / "py4gw-reforged" / "saved").glob("*.json")
        copied = list(folder.rglob(manifest.name))
        self.assertEqual(len(copied), 1)
        self.assertEqual(copied[0].read_bytes(), manifest.read_bytes())

    def test_host_gaps_name_missing_features_only(self):
        from types import SimpleNamespace as NS
        from gwwb_world import world_app
        call = lambda *a: None  # noqa: E731
        full = NS(Map=NS(**{n: call for n in world_app.REQUIRED["map state"][1]}),
                  AgentArray=NS(**{n: call for n in world_app.REQUIRED["agent lists"][1]}),
                  Agent=NS(**{n: call for n in world_app.REQUIRED["agent records"][1]}),
                  PyAgent=NS(get_controlled_character_id=call), PyAgentEvents=NS(peek_events=call),
                  PySkillbar=NS(Skillbar=object), PyParty=NS(PyParty=object), PyMap=NS(),
                  PySystem=NS(get_tick_count64=call), PyQuest=NS(PyQuest=object))
        self.assertEqual(world_app.host_gaps(full), ([], []))
        old = NS(**{**vars(full), "Map": NS(IsMapReady=call), "PySkillbar": NS()})
        with patch.dict(sys.modules, {"PySkillbar": None}):
            self.assertEqual(world_app.host_gaps(old), (["map state"], ["skill bar"]))

    def test_incompatible_host_says_what_is_missing(self):
        from gwwb_world.world_app import HostIncompatible

        def old_host(home):
            raise HostIncompatible(["agent lists", "map state"])
        app = self.app(live_factory=old_host)
        self.assertEqual(app.snapshot["source"], "synthetic")
        self.assertFalse(app.snapshot["live_available"])
        self.assertIn("lacks what GWWB needs to record (agent lists, map state)", app.snapshot["message"])

    def test_optional_gaps_show_in_details(self):
        def partial_host(home):
            world = live(home)
            world.host_missing = ["combat events", "map decor"]
            return world
        app = self.app(live_factory=partial_host)
        self.assertEqual(app.snapshot["host_missing"], ["combat events", "map decor"])
        app.view.show_details = True
        ui = FakeUI()
        app.view.draw(ui, app.snapshot)
        self.assertIn("Not available on this Py4GW, recorded as unknown: combat events, map decor.", ui.lines)

    def test_coverage_button_builds_and_opens_the_map(self):
        opened = []
        app = self.app(opener=opened.append)
        self.record_once(app)
        app.actions.append("coverage")
        app.update()
        self.assertIn("Building the coverage map", app.snapshot["message"])
        until(app, lambda: opened)
        page, = opened
        self.assertEqual(page.name, "coverage-map.html")
        self.assertEqual(page.parent, self.home / "coverage")
        self.assertIn("<title>GWWB Coverage Map</title>", page.read_text(encoding="utf-8"))
        self.assertIn("Coverage map opened in your browser: 1 recordings", app.snapshot["message"])

    def test_coverage_without_recordings_says_so_and_opens_nothing(self):
        opened = []
        app = self.app(opener=opened.append)
        app.actions.append("coverage")
        until(app, lambda: "No saved recording yet" in app.snapshot["message"])
        self.assertEqual(opened, [])

    def test_coverage_when_the_browser_cannot_open(self):
        def refuse(path):
            raise OSError("no browser")
        app = self.app(opener=refuse)
        self.record_once(app)
        app.actions.append("coverage")
        until(app, lambda: "Coverage map saved" in app.snapshot["message"])
        self.assertTrue((self.home / "coverage" / "coverage-map.html").exists())

    def test_coverage_write_failure_is_reported(self):
        app = self.app(opener=lambda path: None)
        (self.home / "coverage").write_text("not a folder")
        self.record_once(app)
        app.actions.append("coverage")
        until(app, lambda: "could not be written" in app.snapshot["message"])

    def test_second_coverage_click_while_building_is_ignored(self):
        import threading
        gate = threading.Event()
        calls = []

        def slow(root, out, **kwargs):
            calls.append(root)
            gate.wait(5)
            return dict(state="empty")
        with patch("gwwb_world.world_coverage.build_local_map", slow):
            app = self.app(opener=lambda path: None)
            app.actions.append("coverage")
            app.update()
            app.actions.append("coverage")
            app.update()
            self.assertIn("still being built", app.snapshot["message"])
            gate.set()
            until(app, lambda: "No saved recording yet" in app.snapshot["message"])
        self.assertEqual(len(calls), 1)

    def test_legacy_notebook_opens_on_demand_only(self):
        made = []
        app = self.app(legacy_factory=lambda home: made.append(Legacy(home)) or made[-1])
        app.update()
        self.assertEqual(made, [])
        app.actions.append("legacy")
        app.update()
        legacy, = made
        self.assertTrue(app.snapshot["legacy_open"])
        app.update()
        self.assertEqual(legacy.updates, 1)
        ui = FakeUI()
        ui.set_next_window_size = lambda *args: None
        app.draw(ui)
        self.assertEqual(legacy.draws, 1)
        app.actions.append("legacy")
        app.update()
        self.assertFalse(app.snapshot["legacy_open"])
        self.assertEqual(legacy.closes, 1)

    def test_legacy_save_failure_keeps_notebook_and_hides_details(self):
        legacy = Legacy(self.home)
        app = WorldApp(self.home, live_factory=live, legacy_factory=lambda home: legacy)
        self.assertIs(app.open_legacy(), legacy)
        legacy.actions.append(("stop", None))
        legacy.fail_close = True
        with self.assertRaises(ValueError):
            app.close()
        self.assertIs(app.legacy, legacy)
        self.assertEqual(legacy.actions, [])
        self.assertTrue(legacy.snapshot["error"])
        self.assertNotIn("PRIVATE_SEED", legacy.snapshot["message"])
        legacy.fail_close = False
        app.close()
        self.assertIsNone(app.legacy)

    def test_view_buttons_drive_the_app(self):
        app = self.app()
        ui = FakeUI(click="start")
        ui.set_next_window_size = lambda *args: None
        app.draw(ui)
        app.update()
        self.assertTrue(app.snapshot["recording"])
        self.assertIn("GWWB — World Recorder", ui.titles[0])


class EntryTests(unittest.TestCase):
    def test_entry_purges_stale_modules_and_opens_without_host(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        spec = importlib.util.spec_from_file_location("world_entry", FOLDER / "GWWB.py")
        entry = importlib.util.module_from_spec(spec)
        ui = FakeUI()
        ui.set_next_window_size = lambda *args: None
        with patch.dict(os.environ, LOCALAPPDATA=temp.name), patch.dict(sys.modules, PyImGui=ui):
            sys.modules.pop("Py4GWCoreLib", None)
            stale = type(sys)("_gwwb_world.stale")
            sys.modules["_gwwb_world.stale"] = stale
            spec.loader.exec_module(entry)
            self.assertIsNone(entry._app)
            self.assertEqual(entry.MODULE_NAME, "GWWB | World Recorder")
            entry.update()
            try:
                self.assertNotIn("_gwwb_world.stale", sys.modules)
                self.assertEqual(entry._app.snapshot["source"], "synthetic")
                entry.draw()
                self.assertEqual(ui.windows, ["begin", "end"])
                self.assertFalse((Path(temp.name) / "GWWB" / "sessions").exists()
                                 and list((Path(temp.name) / "GWWB" / "sessions").rglob("*.gws")))
            finally:
                entry.on_disable()
            self.assertIsNone(entry._app)


class HostReloadTests(unittest.TestCase):
    """The host can load GWWB.py again under the same or a new name."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ui = FakeUI()
        self.ui.set_next_window_size = lambda *args: None
        for patcher in (patch.dict(os.environ, LOCALAPPDATA=temp.name),
                        patch.dict(sys.modules, PyImGui=self.ui)):
            patcher.start()
            self.addCleanup(patcher.stop)
        sys.modules.pop("Py4GWCoreLib", None)
        sys.modules.pop("_gwwb_registry", None)
        self.addCleanup(sys.modules.pop, "_gwwb_registry", None)

    def copy(self, name="py4gw_widget_WorldBuilder_GWWB_py"):
        spec = importlib.util.spec_from_file_location(name, FOLDER / "GWWB.py")
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        self.addCleanup(entry.on_disable)
        return entry

    def test_new_copy_replaces_an_idle_copy_without_busy_notice(self):
        old = self.copy()
        old.on_enable()
        self.assertFalse(old._app.snapshot["busy"])
        new = self.copy()  # Same name, no on_disable for the old copy.
        new.on_enable()
        new.update()
        self.assertFalse(new._app.snapshot["busy"])
        self.assertNotIn("Another GWWB", new._app.snapshot["message"])
        self.assertTrue(old._app.recorder.closed)
        # The old copy's callbacks may still fire: it stands down, draws nothing.
        old.update()
        old.draw()
        self.assertIsNone(old._app)
        self.ui.windows.clear()
        new.draw()
        self.assertEqual(self.ui.windows, ["begin", "end"])
        new._app.actions.append("start")
        new.update()
        self.assertTrue(new._app.snapshot["recording"])

    def test_new_copy_adopts_a_running_recording(self):
        old = self.copy("first")
        old.on_enable()
        old._app.actions.append("start")
        old.update()
        self.assertTrue(old._app.snapshot["recording"])
        app = old._app
        new = self.copy("second")
        new.on_enable()
        self.assertIs(new._app, app)
        self.assertTrue(app.snapshot["recording"])
        old.update()
        self.assertIsNone(old._app)
        new._app.actions.append("stop")
        new.update()
        until(new._app, lambda: not new._app.snapshot["saving"])
        self.assertEqual(new._app.snapshot["last_saved"]["status"], "complete")

    def test_late_update_after_disable_does_not_reopen(self):
        entry = self.copy()
        entry.on_enable()
        entry.on_disable()
        entry.update()
        entry.draw()
        self.assertIsNone(entry._app)
        fresh = self.copy("other")
        fresh.on_enable()
        self.assertFalse(fresh._app.snapshot["busy"])
        entry.on_enable()  # Re-enabled by the user: works again.
        self.assertIsNotNone(entry._app)


if __name__ == "__main__":
    unittest.main()
