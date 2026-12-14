"""SYN-PACKAGE-01-v2. Exercise an extracted package without a live client."""

import hashlib
import importlib.util
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from test_view import FakeUI


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PackageTests(unittest.TestCase):
    def test_from_zip_to_offline_atlas(self):
        source = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
        package = load("widget_packer", source / "package_widget.py")
        data = package.build()
        self.assertEqual(package.build(), data)
        ui = FakeUI(selection={"map": "16"})
        ui.set_next_window_size = lambda *args: None
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp), \
                patch.dict(sys.modules, PyImGui=ui, Py4GWCoreLib=None):
            root = Path(tmp)
            with ZipFile(BytesIO(data)) as archive:
                archive.extractall(root)
            folder = root / "Widgets" / "WorldBuilder"
            self.assertTrue((folder / ".widget").is_file())
            # A previously loaded source module must never mask a missing ZIP entry.
            for name in list(sys.modules):
                if name == "_gwwb_world" or name.startswith("_gwwb_world."):
                    del sys.modules[name]
            entry = load("packaged_widget", folder / "GWWB.py")
            entry.on_enable()
            try:
                legacy = entry._app.open_legacy()
                controller = legacy.controller
                controller.clock = lambda: 10.0

                def settle():
                    while controller.request:
                        controller.request[1].result(timeout=10)
                        controller._poll()
                    entry.update()
                    self.assertFalse(legacy.snapshot["error"])

                def click(key):
                    ui.click = key
                    entry.draw()
                    self.assertEqual(list(legacy.actions)[0][0], key.split("-")[0])
                    entry.update()
                    settle()

                settle()
                job = (16, "enemy", 1, 1)
                self.assertEqual(len(controller.jobs), 5)
                self.assertEqual(controller.jobs[job], "open")
                click("claim-16-enemy-1-1")
                self.assertEqual(controller.jobs[job], "mine")
                click("start-16-enemy-1-1")
                controller.clock = lambda: 10.5
                entry.update()
                click("stop")
                self.assertEqual(controller.jobs[job], "submitted")
                click("atlas")
                visit = root / "GWWB" / "plans" / "synthetic" / "synthetic" / "16-enemy-1-1.json"
                raw = visit.read_bytes()
                page = (controller.directory / "Atlas.html").read_text(encoding="utf-8")
                payload = json.loads(page.split('<script id="data" type="application/json">')[1]
                                     .split("</script>")[0])
                manifest = json.loads(raw)
                self.assertEqual(manifest["version"], 4)
                self.assertEqual(manifest["status"], "complete")
                self.assertEqual(len(manifest["segments"]), 1)
                part = visit.parent / (manifest["segments"][0] + ".gws")
                self.assertEqual(hashlib.sha256(part.read_bytes()).hexdigest(), part.stem)
                self.assertNotIn("observations", json.loads(part.read_bytes())["samples"][0])
                rich_visit, = payload["visits"]
                self.assertEqual({k: rich_visit[k] for k in manifest}, manifest)
                self.assertEqual(len(rich_visit["rich"]), 2)
                self.assertTrue(rich_visit["rich"][0]["entities"][0]["change"])
                self.assertEqual(payload["digests"], [hashlib.sha256(raw).hexdigest()])
                self.assertEqual(len(payload["missing"]), 4)
                self.assertEqual(len(payload["visits"][0]["samples"]), 2)
                self.assertEqual(payload["visits"][0]["category"], "enemy")
                self.assertEqual(payload["visits"][0]["version"], 4)
                quality, = payload["quality"]["visits"]
                self.assertEqual(quality["sha256"], payload["digests"][0])
                self.assertEqual(quality["observations"], 4)
                self.assertIsNone(quality["source_losses"])
                self.assertFalse(list((controller.directory / "journal").glob("*.jsonl")))
                for module in ("atlas", "analysis", "gwmb", "map_layers", "kryta_export",
                               "visit", "quality", "recovery"):
                    path = sys.modules["_gwwb_world." + module].__file__
                    self.assertTrue(Path(path).parent.samefile(folder / "gwwb_world"))
            finally:
                entry.on_disable()
