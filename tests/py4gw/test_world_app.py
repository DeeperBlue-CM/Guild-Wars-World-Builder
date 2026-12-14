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

    def test_second_window_is_refused_without_breaking_the_first(self):
        first = self.app()
        second = self.app()
        self.assertIsNone(second.recorder)
        self.assertTrue(second.snapshot["error"])
        self.assertIn("Another GWWB window", second.snapshot["message"])
        second.actions.append("start")
        second.update()
        first.actions.append("start")
        first.update()
        self.assertTrue(first.snapshot["recording"])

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


if __name__ == "__main__":
    unittest.main()
