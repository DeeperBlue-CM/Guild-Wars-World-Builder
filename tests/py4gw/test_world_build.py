"""SYN-BUILD-01: the widget build id and the stale-install warning, on invented files."""

import importlib.util
from io import BytesIO
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(ROOT / "WorldBuilder"))
from gwwb_world import build  # noqa: E402
from gwwb_world.world_view import UNKNOWN, WorldView  # noqa: E402
from test_world_view import FakeUI  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class BuildTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        (self.folder / "a.py").write_bytes(b"A = 1\n")
        (self.folder / "b.py").write_bytes(b"B = 2\n")
        (self.folder / "notes.txt").write_bytes(b"not code")
        self.clock = Clock()
        self.build = build.Build(self.folder, clock=self.clock, wall=lambda: (2026, 1, 1, 9, 5, 0, 0, 1, 0))

    def test_id_is_short_stable_and_order_free(self):
        self.assertRegex(self.build.id, r"^[0-9a-f]{12}$")
        self.assertEqual(build.fingerprint([("b.py", b"B = 2\n"), ("a.py", b"A = 1\n")]), self.build.id)
        self.assertNotEqual(build.fingerprint([("a.py", b"A = 1\nB"), ("b.py", b" = 2\n")]), self.build.id)
        self.assertEqual(self.build.loaded, "09:05")

    def test_a_changed_file_is_noticed_after_the_check_delay(self):
        (self.folder / "a.py").write_bytes(b"A = 3\n")
        self.assertFalse(self.build.changed(), "checked before the delay")
        self.clock.now = build.CHECK_S
        self.assertTrue(self.build.changed())
        self.assertEqual(self.build.state(), dict(build_id=self.build.id, build_loaded="09:05", build_changed=True))

    def test_the_same_files_written_again_are_not_a_change(self):
        for name in ("a.py", "b.py"):
            path = self.folder / name
            data = path.read_bytes()
            path.unlink()
            path.write_bytes(data)
        (self.folder / "notes.txt").write_bytes(b"other")
        self.clock.now = build.CHECK_S
        self.assertFalse(self.build.changed())

    def test_a_new_module_is_a_change(self):
        (self.folder / "c.py").write_bytes(b"C = 4\n")
        self.clock.now = build.CHECK_S
        self.assertTrue(self.build.changed())

    def test_package_prints_the_id_the_loaded_widget_shows(self):
        spec = importlib.util.spec_from_file_location("widget_packer_build", ROOT / "package_widget.py")
        package = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(package)
        data = package.build()
        with tempfile.TemporaryDirectory() as tmp, ZipFile(BytesIO(data)) as archive:
            archive.extractall(tmp)
            installed = Path(tmp) / "Widgets" / "WorldBuilder" / "gwwb_world"
            self.assertEqual(package.build_id(data), build.read_build(installed))


class BuildViewTests(unittest.TestCase):
    def draw(self, state):
        view = WorldView()
        view.show_details = True
        ui = FakeUI()
        view.draw(ui, state)
        return ui

    def test_details_show_the_build_and_unknown_without_it(self):
        ui = self.draw(dict(build_id="0123456789ab", build_loaded="21:20", build_changed=False))
        self.assertIn("Widget build 0123456789ab  ·  loaded 21:20", ui.lines)
        self.assertFalse(any("widget files were updated" in line for line in ui.lines))
        ui = self.draw({})
        self.assertIn(f"Widget build {UNKNOWN}  ·  loaded {UNKNOWN}", ui.lines)

    def test_updated_files_are_flagged_outside_details(self):
        view = WorldView()
        ui = FakeUI()
        view.draw(ui, dict(build_id="0123456789ab", build_loaded="21:20", build_changed=True))
        self.assertTrue(any("widget files were updated" in line and "Disable and enable" in line
                            for line in ui.lines))


if __name__ == "__main__":
    unittest.main()
