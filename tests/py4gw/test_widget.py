"""SYN-WIDGET-01. Simulate the documented Reforged loader, not a game client."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from test_view import FakeUI

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "tools" / "py4gw" / "WorldBuilder"
sys.path.insert(0, str(FOLDER))
from gwwb_world import create
from gwwb_world.provider import Reforged

JOB = (12, "npc", 1, 1)


def fake_library():
    player = NS(is_living_type=True, pos=NS(x=778899, y=0), z=12)
    npc = NS(is_living_type=True, pos=NS(x=-2.75, y=3, zplane=0), z=0)
    gadget = NS(is_gadget_type=True, pos=NS(x=10.25, y=-3))
    records = {40501: npc, 40502: player, 40503: gadget}
    active = NS(agent_id=40501, dialog_id=9, dialog_id_authoritative=True,
                message="FAKE_PRIVATE")
    return NS(
        Map=NS(IsMapReady=lambda: True, GetMapID=lambda: 12, GetInstanceUptime=lambda: 500,
               GetMapName=lambda n: "Fixture Town" if n == 12 else "Unknown Map ID"),
        AgentArray=NS(GetNPCMinipetArray=lambda: [40502, 40501, 40501, 40504],
                      GetGadgetArray=lambda: [40503]),
        Agent=NS(GetAgentByID=records.get,
                 GetLivingAgentByID=lambda i: NS(login_number=0 if i == 40501 else 555,
                                                 allegiance=6, has_quest=True),
                 GetModelID=lambda i: 17, GetGadgetID=lambda i: 11),
        Dialog=NS(get_active_dialog=lambda: active),
    )


def settle(app):
    while app.controller.request:
        app.controller.request[1].exception(timeout=10)
        app.controller._poll()
    app.update()


class WidgetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.team = self.root / "team"
        self.team.mkdir()
        (self.team / "plan.json").write_bytes((FOLDER / "plan.example.json").read_bytes())
        self.host = fake_library()
        p = patch.dict(sys.modules, {"Py4GWCoreLib": self.host})
        p.start()
        self.addCleanup(p.stop)

    def start_app(self, name="A", source="synthetic", shared=True):
        home = self.root / name
        home.mkdir(exist_ok=True)
        config = dict(source=source, team_folder=str(self.team) if shared else None)
        (home / "settings.json").write_text(json.dumps(config), encoding="utf-8")
        app = create(home)
        self.addCleanup(app.controller.close)
        app.controller.clock = lambda: 10.0
        settle(app)
        return app

    def begin_visit(self, app):
        app.controller.command("claim", JOB)
        settle(app)
        self.assertEqual(app.snapshot["jobs"][JOB], "mine")
        app.controller.command("start", JOB)
        app.update()
        self.assertEqual(app.snapshot["active"], JOB)

    def test_widget_discovery_and_host_callbacks_to_rust(self):
        self.assertTrue((FOLDER / ".widget").is_file())
        self.assertEqual([p.name for p in FOLDER.glob("*.py")], ["GWWB.py"])
        spec = importlib.util.spec_from_file_location("mock_host_widget", FOLDER / "GWWB.py")
        entry = importlib.util.module_from_spec(spec)
        ui = FakeUI()
        ui.set_next_window_size = lambda *args: None
        home = self.root / "GWWB"
        home.mkdir()
        (home / "settings.json").write_text(json.dumps(
            dict(source="py4gw-reforged", team_folder=str(self.team))), encoding="utf-8")
        with patch.dict(os.environ, LOCALAPPDATA=str(self.root)), patch.dict(sys.modules, PyImGui=ui):
            spec.loader.exec_module(entry)
            self.assertIsNone(entry._app)
            entry.on_enable()
            self.assertIsNotNone(entry._app)
            app = entry._app.open_legacy()
            self.assertIsNotNone(app)
            try:
                app.controller.clock = lambda: 100.0
                settle(app)
                for key in ["claim-12-npc-1-1", "start-12-npc-1-1"]:
                    ui.click = key
                    entry.draw()
                    entry.update()
                    settle(app)
                # The draw callback may be absent for entire samples.
                app.controller.clock = lambda: 100.5
                entry.update()
                self.assertEqual(app.snapshot["observations"], 2)
                ui.click = "stop"
                entry.draw()
                entry.update()
                settle(app)
                self.assertEqual(app.snapshot["jobs"][JOB], "submitted")
                self.assertIn("Fixture Town", " ".join(ui.lines))
                # World Recorder window, then the legacy notebook window, on each draw.
                self.assertEqual(ui.windows, ["begin", "end"] * 6)
            finally:
                entry.on_disable()
        path, = (self.team / "py4gw-reforged").glob("*.json")
        local, = home.glob("visits/*/*/archive/*.json")
        self.assertEqual(path.read_bytes(), local.read_bytes())
        for forbidden in [b"40501", b"40502", b"FAKE_PRIVATE", b"778899", b"555", b"Fixture Town"]:
            self.assertNotIn(forbidden, path.read_bytes())
        result = subprocess.run(["cargo", "run", "--quiet", "--offline", "--locked", "--",
                                 "visit", str(path)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("2 samples | 2 observations | 0 unknown z", result.stdout)
        self.assertIn(local.stem, result.stdout)

    def test_provider_categories_unknown_and_transient_ids(self):
        h = self.host
        reader = Reforged(h.Map, h.AgentArray, h.Agent, h.Dialog)
        npc, = reader.sample("npc")
        self.assertEqual((npc["local_id"], npc["z"], npc["plane"]), (1, 0, 0))
        h.Agent.GetLivingAgentByID = lambda i: None
        self.assertEqual(reader.sample("npc"), [])
        h.AgentArray.GetNPCMinipetArray = lambda: [40501]
        h.Agent.GetLivingAgentByID = lambda i: NS(login_number=0)
        self.assertEqual(reader.sample("npc")[0]["local_id"], 2)
        gadget, = reader.sample("gadget")
        self.assertEqual((gadget["model_id"], gadget["z"], gadget["plane"]), (11, None, None))
        self.assertEqual(reader.sample("dialogue")[0]["dialogue_ref"], 9)
        h.Dialog.get_active_dialog().dialog_id_authoritative = False
        self.assertEqual(reader.sample("dialogue"), [])

    def test_two_contributors_and_restart_after_failed_deposit(self):
        a, b = self.start_app(), self.start_app("B")
        self.begin_visit(a)
        b.controller.command("claim", JOB)
        settle(b)
        self.assertTrue(b.snapshot["error"])
        b.controller.command("refresh")
        settle(b)
        self.assertEqual(b.snapshot["jobs"][JOB], "busy")
        plan = self.team / "plan.json"
        original = plan.read_bytes()
        plan.write_bytes(b"corrupt")
        a.controller.command("stop")
        settle(a)
        self.assertEqual(a.snapshot["pending"], JOB)
        self.assertTrue(a.snapshot["error"])
        path, = (a.controller.directory / "pending").glob("*.json")
        data = path.read_bytes()
        a.controller.close()
        plan.write_bytes(original)
        restored = self.start_app()
        self.assertEqual(restored.snapshot["pending"], JOB)
        restored.controller.command("retry")
        settle(restored)
        self.assertIsNone(restored.snapshot["pending"])
        self.assertEqual(len(restored.snapshot["jobs"]), 5)
        self.assertFalse(path.exists())
        b.controller.command("refresh")
        settle(b)
        self.assertEqual(b.snapshot["jobs"][JOB], "submitted")
        submitted, = (self.team / "synthetic").glob("*.json")
        self.assertEqual(submitted.read_bytes(), data)

    def test_disk_failure_during_transition_never_submits_partial(self):
        app = self.start_app(source="py4gw-reforged")
        self.begin_visit(app)
        app.actions.append(("stop", None))
        self.host.Map.GetMapID = lambda: 99
        with patch("gwwb_world.controller.save_visit", side_effect=OSError("disk full")):
            app.update()
            settle(app)
        self.assertIsNone(app.controller.active)
        self.assertEqual(app.snapshot["pending"], JOB)
        self.host.Map.GetMapID = lambda: 12
        app.update()
        app.controller.command("retry")
        settle(app)
        self.assertIsNone(app.controller.pending)
        self.assertTrue(list((app.controller.directory / "partial").glob("*.json")))
        self.assertFalse(list((self.team / "py4gw-reforged").glob("*.json")))

    def test_transition_interruption_keeps_private_partial(self):
        for i, event in enumerate(["switch", "load", "reset", "stall", "failure"]):
            with self.subTest(event=event):
                self.host.Map = fake_library().Map
                app = self.start_app(source="py4gw-reforged")
                self.begin_visit(app)
                if event == "switch":
                    self.host.Map.GetMapID = lambda: 99
                elif event == "load":
                    self.host.Map.IsMapReady = lambda: False
                elif event == "reset":
                    self.host.Map.GetInstanceUptime = lambda: 10
                elif event == "stall":
                    app.controller.clock = lambda: 12.0
                else:
                    app.controller.clock = lambda: 10.5
                    app.controller.provider.capture = lambda category, t_ms: 1 / 0
                app.update()
                settle(app)
                self.assertIsNone(app.snapshot["active"])
                self.assertTrue(app.snapshot["error"])
                self.assertTrue(list((app.controller.directory / "partial").glob("*.json")))
                self.assertFalse(list((self.team / "py4gw-reforged").glob("*.json")))
                app.controller.close()

    def test_default_is_synthetic_local_even_with_present_host(self):
        app = create(self.root / "private")
        self.addCleanup(app.controller.close)
        settle(app)
        self.assertFalse(app.snapshot["shared"])
        self.assertEqual(app.snapshot["source"], "synthetic")
        self.assertIn(JOB, app.snapshot["jobs"])
        self.assertFalse((self.team / "synthetic").exists())

    def test_wrong_map_and_empty_visit_never_submit(self):
        self.host.Map.GetMapID = lambda: 99
        app = self.start_app(source="py4gw-reforged")
        app.controller.command("claim", JOB)
        settle(app)
        app.controller.command("start", JOB)
        self.assertIsNone(app.controller.active)
        self.host.Map.GetMapID = lambda: 12
        self.host.AgentArray.GetNPCMinipetArray = lambda: []
        app.update()
        app.controller.command("start", JOB)
        app.update()
        app.controller.command("stop")
        self.assertIsNone(app.controller.pending)
        app.controller.command("cancel")
        self.assertIsNone(app.controller.active)
        self.assertFalse(list((self.team / "py4gw-reforged").glob("*.json")))
