"""SYN-MAPLAYER-01. Explored areas on the in-game mission map.

Synthetic recordings only (SYN-WORLD-01 world, maps 7 and 8), recorded in a
temporary home. The Py4GW drawing API is replaced by fakes that record calls.
"""
from concurrent.futures import Future
import json
from pathlib import Path
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "WorldBuilder"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import world_demo  # noqa: E402
from WorldBuilder.gwwb_world import exploration as ex  # noqa: E402
from WorldBuilder.gwwb_world import world_overlay as wo  # noqa: E402
from WorldBuilder.gwwb_world.world_coverage import _session  # noqa: E402
from WorldBuilder.gwwb_world.world_overlay_host import MissionMapPainter, argb  # noqa: E402
from WorldBuilder.gwwb_world.world_view import WorldView  # noqa: E402
from test_world_view import FakeUI  # noqa: E402

SOURCE = "synthetic"


def cells_of(rects):
    return {(i, j) for i0, j0, i1, j1 in rects for i in range(i0, i1) for j in range(j0, j1)}


class Inline:
    """A pool that runs the job at once, so tests need no thread."""

    def __init__(self):
        self.jobs = []

    def submit(self, fn, *args, **kwargs):
        self.jobs.append(args)
        future = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except Exception as error:  # noqa: BLE001 - delivered like a real pool would.
            future.set_exception(error)
        return future

    def shutdown(self, **_):
        pass


class Paused(Inline):
    """Keeps every job pending until release()."""

    def submit(self, fn, *args, **kwargs):
        self.jobs.append((fn, args, kwargs))
        self.future = Future()
        return self.future

    def release(self):
        fn, args, kwargs = self.jobs[-1]
        self.future.set_result(fn(*args, **kwargs))


class Painter:
    def __init__(self, fail=False):
        self.sets, self.draws, self.clears, self.fail = [], [], 0, fail

    def set_layers(self, map_id, layers):
        if self.fail:
            raise RuntimeError("PRIVATE_SEED native error")
        self.sets.append((map_id, {name: (quads, rgba) for name, quads, rgba in layers}))

    def clear(self):
        self.clears += 1

    def draw(self, map_id):
        self.draws.append(map_id)
        return True


class Recorder:
    def __init__(self, root):
        self.root = root
        self.recording = False
        self.sessions = []
        self.current_map, self.ready = 7, True
        self.last_self, self.self_seq = None, 0

    def walk(self, t, x, y, plane=0, map_id=7, track=1):
        self.last_self = (map_id, t, track, x, y, plane, 500)
        self.self_seq += 1


class GeometryTests(unittest.TestCase):
    def test_rectangles_cover_each_cell_once(self):
        cells = {(0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (2, 1), (5, 1), (0, 3), (1, 3), (2, 3), (-4, -2)}
        rects, cut = wo.rectangles(cells)
        self.assertFalse(cut)
        self.assertEqual(cells_of(rects), cells)
        self.assertEqual(sum((r[2] - r[0]) * (r[3] - r[1]) for r in rects), len(cells))
        # Rows 0-1 merge, row 3 has the same run but row 2 is empty: kept apart.
        self.assertIn((0, 0, 3, 2), rects)
        self.assertIn((0, 3, 3, 4), rects)
        self.assertEqual(len(rects), 4)
        self.assertEqual(wo.rectangles(set(cells)), (rects, False))

    def test_rectangles_are_capped_and_say_so(self):
        cells = {(2 * i, 0) for i in range(10)}
        rects, cut = wo.rectangles(cells, limit=3)
        self.assertTrue(cut)
        self.assertEqual(len(rects), 3)
        self.assertEqual(wo.rectangles(set()), ([], False))

    def test_polygons_are_in_host_units(self):
        quad, = wo.polygons([(1, -1, 3, 0)])
        self.assertEqual(quad, ((256, -256), (768, -256), (768, 0), (256, 0)))


class TrailTests(unittest.TestCase):
    def test_plausible_step_fills_the_crossed_cells(self):
        trail = wo.LiveTrail()
        self.assertTrue(trail.add(7, 0, 1, 10.0, 10.0, 0, 500))
        self.assertFalse(trail.add(7, 250, 1, 20.0, 10.0, 0, 500))
        self.assertTrue(trail.add(7, 1250, 1, 20.0 + 3 * 256, 10.0, 0, 500))
        self.assertEqual(trail.cells[7], {(0, 0), (1, 0), (2, 0), (3, 0)})

    def test_no_corridor_across_a_jump_a_plane_change_or_another_character(self):
        cases = [
            (7, 500, 1, 5000.0, 10.0, 0),     # 10 000 units/s: a teleport.
            (7, 5000, 1, 600.0, 10.0, 0),     # Ten intervals of silence.
            (7, 500, 1, 600.0, 10.0, 3),      # Another plane.
            (7, 500, 2, 600.0, 10.0, 0),      # Another self track.
            (8, 500, 1, 600.0, 10.0, 0),      # Another map.
        ]
        for case in cases:
            trail = wo.LiveTrail()
            trail.add(7, 0, 1, 10.0, 10.0, 0, 500)
            trail.add(*case, 500)
            walked = set().union(*trail.cells.values())
            self.assertEqual(walked, {(0, 0), (trail.grid.cell(case[3], case[4]))}, case)

    def test_unknown_plane_is_drawn_but_never_connected(self):
        trail = wo.LiveTrail()
        trail.add(7, 0, 1, 10.0, 10.0, None, 500)
        trail.add(7, 500, 1, 600.0, 10.0, None, 500)
        self.assertEqual(trail.cells[7], {(0, 0), (2, 0)})

    def test_bad_samples_are_ignored(self):
        trail = wo.LiveTrail()
        for sample in ((None, 0, 1, 1.0, 1.0, 0), (7, 0, 1, None, 1.0, 0), (7, 0, 1, float("nan"), 1.0, 0),
                       (7, None, 1, 1.0, 1.0, 0)):
            self.assertFalse(trail.add(*sample, 500))
        self.assertEqual(sum(map(len, trail.cells.values())), 0)


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.temp.name) / "home"
        cls.first = Path(world_demo.record(cls.home))
        cls.second = Path(world_demo.record(cls.home, until=3000))
        cls.root = cls.home / "sessions" / SOURCE
        (cls.root / "saved" / ("e" * 64 + ".json")).write_bytes(b'{"format":"gwwb-session"}')

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def expected(self, map_id):
        walked, compass = set(), set()
        for path in (self.first, self.second):
            _, item, _ = _session(path, False)
            for (scope_map, _), scope in item["scopes"].items():
                if scope_map == map_id:
                    walked |= {c for c, e in scope["cells"].items() if e["t"]}
                    compass |= {c for c, e in scope["cells"].items() if e["p"] and not e["t"]}
        return walked, compass - walked

    def test_reads_only_the_recordings_of_the_map(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        for map_id in (7, 8):
            result = wo.read_history(self.root, map_id)
            walked, compass = self.expected(map_id)
            self.assertTrue(walked)
            self.assertEqual(set(result["walked"]), walked)
            self.assertEqual(set(result["compass"]), compass)
            self.assertFalse(result["walked"] & result["compass"])
            self.assertEqual(result["skipped"], 1)
        self.assertEqual({p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}, before)

    def test_unseen_map_and_missing_folder_are_empty(self):
        result = wo.read_history(self.root, 99)
        self.assertEqual((result["walked"], result["compass"], result["sessions"]), (frozenset(), frozenset(), 0))
        missing = wo.read_history(Path(self.temp.name) / "nowhere", 7)
        self.assertEqual((missing["sessions"], missing["skipped"]), (0, 0))

    def test_each_recording_is_scanned_once_then_read_from_the_cache(self):
        cache = Path(self.temp.name) / "cache"
        recordings = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        first = wo.read_history(self.root, 7, cache_dir=cache)
        self.assertEqual(first["cached"], 0)
        self.assertEqual(len(list(cache.glob("*.json"))), 2)
        for map_id in (7, 8):
            again = wo.read_history(self.root, map_id, cache_dir=cache)
            plain = wo.read_history(self.root, map_id)
            self.assertEqual(again["cached"], sum(map_id in wo._session_of(p)[1] for p in (self.first, self.second)))
            for key in ("walked", "compass", "sessions", "skipped"):
                self.assertEqual(again[key], plain[key], key)
        self.assertEqual({p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}, recordings)

    def test_a_cache_that_does_not_match_is_rebuilt(self):
        cache = Path(self.temp.name) / "cache-damaged"
        wo.read_history(self.root, 7, cache_dir=cache)
        damaged, other = sorted(cache.glob("*.json"))
        damaged.write_bytes(b"{not json")
        document = json.loads(other.read_text())
        document["rules"]["max_speed"] = 1
        other.write_text(json.dumps(document))
        result = wo.read_history(self.root, 7, cache_dir=cache)
        self.assertEqual(result["cached"], 0)
        self.assertEqual(set(result["walked"]), self.expected(7)[0])
        self.assertEqual(wo.read_history(self.root, 7, cache_dir=cache)["cached"], 2)

    def test_an_unwritable_cache_only_costs_time(self):
        blocked = Path(self.temp.name) / "blocked"
        blocked.write_bytes(b"a file, not a folder")
        result = wo.read_history(self.root, 7, cache_dir=blocked)
        self.assertEqual((set(result["walked"]), result["cached"]), (self.expected(7)[0], 0))

    def test_session_limit_is_counted(self):
        result = wo.read_history(self.root, 7, max_sessions=1)
        self.assertEqual((result["sessions"], result["omitted"]), (1, 1))


class OverlayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home"
        world_demo.record(self.home)
        self.root = self.home / "sessions" / SOURCE
        self.recorder = Recorder(self.root)
        self.painter = Painter()
        self.pool = Inline()
        self.overlay = wo.ExplorationOverlay(self.root, self.painter, pool=self.pool)

    def test_history_is_read_once_per_map_and_drawn(self):
        self.overlay.tick(self.recorder)
        self.overlay.tick(self.recorder)
        self.assertEqual(len(self.pool.jobs), 1)
        map_id, layers = self.painter.sets[-1]
        self.assertEqual(map_id, 7)
        self.assertEqual(list(layers), list(wo.LAYERS))
        self.assertTrue(layers["walked"][0])
        self.assertEqual(layers["new"][0], [])
        self.assertEqual(layers["walked"][1], wo.COLORS["walked"])
        self.overlay.draw()
        self.assertEqual(self.painter.draws, [7])
        state = self.overlay.state()
        self.assertEqual(state["overlay_walked"], len(wo.read_history(self.root, 7)["walked"]))
        self.assertEqual((state["overlay_sessions"], state["overlay_new"], state["overlay_loading"]), (1, 0, False))

    def test_unknown_until_read_and_nothing_drawn_meanwhile(self):
        pool = Paused()
        overlay = wo.ExplorationOverlay(self.root, self.painter, pool=pool)
        overlay.tick(self.recorder)
        state = overlay.state()
        self.assertTrue(state["overlay_loading"])
        self.assertIsNone(state["overlay_walked"])
        self.assertIsNone(state["overlay_compass"])
        # The empty "new" layer is shown at once; saved layers wait for the read.
        _, layers = self.painter.sets[-1]
        self.assertEqual(layers["walked"][0], [])
        pool.release()
        overlay.tick(self.recorder)
        self.assertTrue(self.painter.sets[-1][1]["walked"][0])
        self.assertFalse(overlay.state()["overlay_loading"])

    def test_recording_in_progress_adds_new_cells_only_outside_saved_ones(self):
        self.overlay.tick(self.recorder)
        walked = wo.read_history(self.root, 7)["walked"]
        inside = next(iter(walked))
        self.recorder.recording = True
        self.recorder.walk(1000, inside[0] * 256 + 1.0, inside[1] * 256 + 1.0)
        self.overlay.tick(self.recorder)
        self.assertEqual(self.overlay.state()["overlay_new"], 0)
        self.recorder.walk(1500, 9_000_000.0, 9_000_000.0)
        self.overlay.tick(self.recorder)
        _, layers = self.painter.sets[-1]
        self.assertEqual(len(layers["new"][0]), 1)
        self.assertEqual(self.overlay.state()["overlay_new"], 1)
        pushes = len(self.painter.sets)
        self.overlay.tick(self.recorder)  # Same sample: nothing to redraw.
        self.assertEqual(len(self.painter.sets), pushes)

    def test_a_new_saved_recording_is_read_again(self):
        self.overlay.tick(self.recorder)
        self.recorder.sessions = [object()]
        self.overlay.tick(self.recorder)
        self.assertEqual(len(self.pool.jobs), 2)

    def test_a_new_recording_starts_an_empty_trail(self):
        self.recorder.recording = True
        self.recorder.walk(1000, 9_000_000.0, 9_000_000.0)
        self.overlay.tick(self.recorder)
        self.assertEqual(self.overlay.state()["overlay_new"], 1)
        self.recorder.recording = False
        self.overlay.tick(self.recorder)
        self.recorder.recording, self.recorder.self_seq, self.recorder.last_self = True, 0, None
        self.overlay.tick(self.recorder)
        self.assertEqual(self.overlay.state()["overlay_new"], 0)

    def test_map_change_and_loading_screens(self):
        self.overlay.tick(self.recorder)
        self.recorder.ready = False
        self.overlay.tick(self.recorder)
        self.overlay.draw()
        self.assertEqual(self.painter.draws, [])
        self.recorder.current_map, self.recorder.ready = 8, True
        self.overlay.tick(self.recorder)
        self.assertEqual(self.painter.sets[-1][0], 8)
        self.overlay.draw()
        self.assertEqual(self.painter.draws, [8])

    def test_switching_off_clears_and_stops_reading(self):
        self.overlay.set_enabled(False)
        self.assertEqual(self.painter.clears, 1)
        self.overlay.tick(self.recorder)
        self.overlay.draw()
        self.assertEqual((self.pool.jobs, self.painter.sets, self.painter.draws), ([], [], []))
        self.overlay.set_enabled(True)
        self.overlay.tick(self.recorder)
        self.assertEqual(self.painter.sets[-1][0], 7)

    def test_a_painter_failure_turns_the_layer_off_without_raising(self):
        painter = Painter(fail=True)
        overlay = wo.ExplorationOverlay(self.root, painter, pool=self.pool)
        overlay.tick(self.recorder)
        state = overlay.state()
        self.assertFalse(state["overlay_enabled"])
        self.assertIn("could not draw", state["overlay_message"])
        self.assertNotIn("PRIVATE_SEED", json.dumps(state))
        overlay.set_enabled(True)
        self.assertFalse(overlay.enabled)

    def test_a_failed_read_is_counted_not_fatal(self):
        def broken(*_):
            raise OSError("PRIVATE_SEED")
        from unittest.mock import patch
        with patch.object(wo, "read_history", broken):
            self.overlay.tick(self.recorder)
            self.overlay.tick(self.recorder)
        state = self.overlay.state()
        self.assertEqual((state["overlay_walked"], state["overlay_skipped"]), (0, 1))
        self.assertTrue(state["overlay_enabled"])

    def test_without_painter_the_layer_is_unavailable(self):
        overlay = wo.ExplorationOverlay(self.root, None, pool=self.pool)
        overlay.tick(self.recorder)
        overlay.draw()
        state = overlay.state()
        self.assertEqual((state["overlay_available"], state["overlay_enabled"]), (False, False))
        self.assertEqual(self.pool.jobs, [])


# Py4GW painter ---------------------------------------------------------------------


class Vec2:
    def __init__(self, x, y):
        self.xy = (x, y)


class Space:
    def __init__(self, log):
        self.log = log

    def __getattr__(self, name):
        return lambda *args: self.log.append((name, *args))


class Renderer:
    def __init__(self):
        self.log = []
        self.world_space = Space(self.log)
        self.mask = Space(self.log)

    def set_primitives(self, shapes, color):
        self.log.append(("set_primitives", [[v.xy for v in s] for s in shapes], color))

    def inverse_rendering(self, value):
        self.log.append(("inverse_rendering", value))

    def render(self):
        self.log.append(("render",))


class Mission:
    def __init__(self):
        self.open = True

    def IsWindowOpen(self):
        return self.open

    def GetAdjustedZoom(self, zoom, zoom_offset=0.0):
        return zoom + zoom_offset


class MapApi:
    def __init__(self):
        self.MissionMap = Mission()
        self.map_id = 7

    def GetMapID(self):
        return self.map_id


class Projection:
    def __init__(self):
        self.ok = True
        self.zoom, self.scale_x = 2.0, 0.5
        self.left, self.top, self.width, self.height = 10.0, 20.0, 300.0, 200.0

    def refresh(self):
        return self.ok

    def game_to_screen(self, x, y):
        return (100.0 + x, 50.0 - y)


class PainterHostTests(unittest.TestCase):
    def setUp(self):
        self.map, self.proj, self.made = MapApi(), Projection(), []

        def make():
            renderer = Renderer()
            self.made.append(renderer)
            return renderer
        self.painter = MissionMapPainter(self.map, make, Vec2, self.proj)
        quad = ((0, 0), (256, 0), (256, 256), (0, 256))
        self.painter.set_layers(7, [("compass", [], (1, 2, 3, 4)), ("walked", [quad], (110, 230, 205, 105))])

    def test_geometry_is_sent_once_in_host_units(self):
        compass, walked = self.made
        self.assertEqual(compass.log[0], ("set_world_space", True))
        self.assertEqual(walked.log[-1], ("set_primitives", [[(0.0, 0.0), (256.0, 0.0), (256.0, 256.0), (0.0, 256.0)]],
                                          argb((110, 230, 205, 105))))
        self.assertEqual(argb((255, 0, 0, 128)), 0x80FF0000)
        self.assertEqual(argb((300, -5, 0, 255)), 0xFFFF0000)

    def test_draw_uses_the_mission_map_transform_and_clip(self):
        compass, walked = self.made
        compass.log.clear()
        walked.log.clear()
        self.assertTrue(self.painter.draw(7))
        self.assertEqual(compass.log, [])  # An empty layer is never rendered.
        self.assertEqual(walked.log, [
            ("inverse_rendering", False), ("set_rectangle_mask", True),
            ("set_rectangle_mask_bounds", 10.0, 20.0, 300.0, 200.0),
            ("set_pan", 100.0, 50.0), ("set_zoom", 0.02), ("set_scale", 0.5), ("render",)])

    def test_nothing_is_drawn_unless_the_map_is_open_and_current(self):
        self.assertFalse(self.painter.draw(8))
        self.assertFalse(self.painter.draw(None))
        self.map.map_id = 8
        self.assertFalse(self.painter.draw(7))
        self.map.map_id = 7
        self.map.MissionMap.open = False
        self.assertFalse(self.painter.draw(7))
        self.map.MissionMap.open = True
        self.proj.ok = False
        self.assertFalse(self.painter.draw(7))
        self.assertNotIn(("render",), self.made[1].log)

    def test_clear_empties_every_layer(self):
        self.painter.clear()
        self.assertFalse(self.painter.draw(7))
        self.assertEqual(self.made[1].log[-1], ("set_primitives", [], 0))

    def test_outside_the_host_it_cannot_be_built(self):
        with self.assertRaises(ImportError):
            MissionMapPainter.from_host()


# View ---------------------------------------------------------------------------------


class ViewTests(unittest.TestCase):
    def frame(self, **state):
        ui = FakeUI()
        WorldView().draw(ui, dict(dict(source="py4gw-reforged", ready=True, current_map=7), **state))
        return ui

    def test_button_and_legend_follow_the_layer(self):
        off = self.frame(overlay_available=True, overlay_enabled=False)
        self.assertIn("Map layer: Off", off.labels)
        self.assertNotIn("walked", off.joined)
        on = self.frame(overlay_available=True, overlay_enabled=True, overlay_loading=True)
        self.assertIn("Map layer: On", on.labels)
        for text in ("On the mission map (U)", "[#] walked", "[.] compass range", "[+] new", "Reading your recordings"):
            self.assertIn(text, on.joined)

    def test_no_button_outside_the_game_and_failure_is_explained(self):
        sim = self.frame(source="synthetic", overlay_available=False, overlay_enabled=False)
        self.assertFalse(any("map_layer" in b for b in sim.buttons))
        failed = self.frame(overlay_available=True, overlay_enabled=False,
                            overlay_message=wo._MESSAGES["failed"])
        self.assertIn("[!] The map layer stopped", failed.joined)

    def test_clicking_the_button_asks_for_the_toggle(self):
        ui = FakeUI(click="map_layer")
        action = WorldView().draw(ui, dict(source="py4gw-reforged", overlay_available=True, overlay_enabled=True))
        self.assertEqual(action, ("map_layer", None))

    def test_details_show_unknown_as_dashes(self):
        view = WorldView()
        view.show_details = True
        view.show_technical = True
        ui = FakeUI()
        view.draw(ui, dict(source="py4gw-reforged", overlay_available=True, overlay_enabled=True,
                           overlay_walked=None, overlay_truncated=True, overlay_skipped=2))
        text = ui.joined
        self.assertIn("Map layer  — walked", text)
        self.assertIn("2 recordings could not be read", text)
        self.assertIn("shows only part of this map", text)



# Application ----------------------------------------------------------------------------


class AppTests(unittest.TestCase):
    def setUp(self):
        from test_world_app import live
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home"
        self.live = live
        self.painters = []

    def painter(self):
        painter = Painter()
        self.painters.append(painter)
        return painter

    def app(self, **kwargs):
        from gwwb_world.world_app import WorldApp
        kwargs.setdefault("live_factory", self.live)
        kwargs.setdefault("painter_factory", self.painter)
        app = WorldApp(self.home, **kwargs)
        self.addCleanup(app.close)
        return app

    def test_layer_is_on_in_game_and_the_choice_is_kept(self):
        from gwwb_world.world_app import PREFERENCES
        app = self.app()
        self.assertTrue(app.snapshot["overlay_available"])
        self.assertTrue(app.snapshot["overlay_enabled"])
        app.actions.append("map_layer")
        app.update()
        self.assertFalse(app.snapshot["overlay_enabled"])
        self.assertEqual(json.loads((self.home / PREFERENCES).read_text())["map_layer"], False)
        self.assertEqual(app.overlay.cache_dir, self.home / "cache" / "map-layer" / "py4gw-reforged")
        app.close()
        again = self.app()
        self.assertFalse(again.snapshot["overlay_enabled"])

    def test_draw_reaches_the_painter_after_the_window(self):
        class WindowUI(FakeUI):
            def set_next_window_size(self, *_):
                pass
        app = self.app()
        from test_world_app import until
        until(app, lambda: app.overlay._shown is not None)
        app.draw(WindowUI())
        painter, = self.painters
        self.assertTrue(painter.sets)
        self.assertEqual(painter.draws, [app.recorder.current_map])

    def test_simulation_and_missing_host_have_no_layer(self):
        from test_world_app import no_host
        for kwargs in (dict(live_factory=no_host), dict(painter_factory=None)):
            app = self.app(**kwargs)
            self.assertFalse(app.snapshot["overlay_available"])
            app.actions.append("map_layer")
            app.update()
            self.assertFalse(app.snapshot["overlay_enabled"])
            app.close()

        def broken():
            raise ImportError("Py4GWCoreLib")
        app = self.app(painter_factory=broken)
        self.assertFalse(app.snapshot["overlay_available"])
        self.assertEqual(app.snapshot["source"], "py4gw-reforged")

    def test_mode_switch_keeps_the_layer_choice(self):
        from gwwb_world.world_app import PREFERENCES
        app = self.app()
        app.actions.append("map_layer")
        app.update()
        app.actions.append("simulation")
        app.update()
        self.assertEqual(json.loads((self.home / PREFERENCES).read_text()),
                         {"mode": "simulation", "map_layer": False})
        self.assertFalse(app.snapshot["overlay_available"])


if __name__ == "__main__":
    unittest.main()
