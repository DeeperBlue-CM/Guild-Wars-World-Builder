"""SYN-WORLD-VIEW-01-v1: render synthetic World Recorder states through the PyImGui call surface."""

import copy
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"))
from gwwb_world.world_view import DEFAULT_HINT, TITLE, UNKNOWN, WorldView, coverage_label  # noqa: E402

# Point GWWB_PYIMGUI_STUBS at <Py4GW install>/stubs/PyImGui.pyi to check the host declarations.
STUBS = Path(os.environ.get("GWWB_PYIMGUI_STUBS") or "PyImGui-stubs-not-configured.pyi")
COUNTS = ("NPCs or minipets", "Enemies", "Allies", "Summons", "Objects")


class FakeUI:
    """Only the PyImGui functions the view may call. Anything else raises AttributeError."""

    CALLS = ("begin", "end", "get_content_region_avail", "text", "text_wrapped", "text_colored",
             "same_line", "spacing", "separator", "button", "input_text")

    def __init__(self, click=None, visible=True, width=320, typed=None):
        self.click = click
        self.typed = typed
        self.inputs = []
        self.visible = visible
        self.width = width
        self.windows = []
        self.titles = []
        self.lines = []
        self.colored = []
        self.buttons = []
        self.labels = []
        self.joins = 0

    def begin(self, name):
        self.windows.append("begin")
        self.titles.append(name)
        return self.visible

    def end(self):
        self.windows.append("end")

    def get_content_region_avail(self):
        return self.width, 420.0

    def text(self, value):
        assert type(value) is str
        self.lines.append(value)

    text_wrapped = text

    def text_colored(self, color, value):
        assert len(color) == 4
        self.colored.append((color, value))
        self.text(value)

    def same_line(self):
        self.joins += 1

    def spacing(self):
        pass

    def separator(self):
        pass

    def input_text(self, label, text=""):
        caption, key = label.split("##")
        assert caption and key and type(text) is str
        self.inputs.append(key)
        return self.typed if self.typed is not None else text

    def button(self, label):
        caption, key = label.split("##")
        assert caption and key
        self.labels.append(caption)
        self.buttons.append(key)
        return key == self.click

    @property
    def joined(self):
        return " | ".join(self.lines)


def recording_state(**changes):
    state = dict(
        source="py4gw-reforged", recording=True, saving=False, current_map=430,
        map_name="Plains of Jarin", ready=True, elapsed_ms=272_400, frames=545, tracks=96,
        events=1284, spans=2, maps=[430, 431], unsynced=3, durable=1200, peak_queue=12,
        slowest_write_ms=18.04, slowest_sample_ms=4.25, interval_ms=500, recovered=1,
        damaged=0, sessions=4, last_saved=None, message="Recording. Unknown values stay unknown.",
        error=False,
        visible=dict(self=1, ally=2, neutral=1, enemy=38, spirit_pet=1, minion=1,
                     npc_minipet=24, gadget=4, item=1),
    )
    state.update(changes)
    return state


def idle_state(**changes):
    state = recording_state(recording=False, elapsed_ms=0, frames=0, tracks=0, events=0, spans=0,
                            visible={}, maps=[], unsynced=0, durable=0, peak_queue=0,
                            slowest_write_ms=0.0, slowest_sample_ms=0.0, message="")
    state.update(changes)
    return state


class WorldViewTests(unittest.TestCase):
    def setUp(self):
        self.view = WorldView()

    def frame(self, state, expected=None, **options):
        ui = FakeUI(**options)
        before = copy.deepcopy(state)
        self.assertEqual(self.view.draw(ui, state), expected)
        self.assertEqual(before, state)
        self.assertEqual(ui.windows, ["begin", "end"])
        self.assertEqual(ui.titles, [TITLE])
        self.assertEqual(len(set(ui.buttons)), len(ui.buttons), ui.buttons)
        self.assertNotIn("%", ui.joined.replace("%LOCALAPPDATA%", ""))  # Only with a denominator.
        return ui

    def test_idle_offers_start_and_explains_without_counts(self):
        ui = self.frame(idle_state(), ("start", None), click="start")
        self.assertEqual(ui.buttons, ["start", "coverage", "details"])
        self.assertIn("Plains of Jarin", ui.lines)
        self.assertIn("[ ] Ready", ui.lines)
        self.assertFalse([line for line in ui.lines if line.startswith("Coverage")])  # No value to show.
        self.assertIn("Press Start Recording, play normally, then Stop & Save.", ui.lines)
        for label in COUNTS + ("Events",):
            self.assertNotIn(label, ui.joined)
        self.frame(idle_state(), ("coverage", None), click="coverage")

    def test_waiting_for_map_names_unknown_and_numbered_maps(self):
        ui = self.frame(idle_state(ready=False, current_map=None, map_name=None))
        self.assertIn("Map unknown", ui.lines)
        self.assertIn("[..] Waiting for map", ui.lines)
        self.assertIn("Recording begins once a map has loaded.", ui.lines)
        self.assertIn("start", ui.buttons)
        ui = self.frame(idle_state(ready=True, current_map=430, map_name=None))
        self.assertIn("Map 430", ui.lines)
        self.assertIn("[ ] Ready", ui.lines)
        ui = self.frame(idle_state(map_name="Bad\nname"))
        self.assertIn("Map 430", ui.lines)

    def test_recording_shows_grouped_last_sample_counts_and_stop(self):
        ui = self.frame(recording_state(), ("stop", None), click="stop")
        self.assertIn("[REC] Recording 04:32", ui.lines)
        self.assertEqual(ui.buttons, ["stop", "coverage", "details"])
        self.assertEqual(ui.labels[0], "Stop & Save")
        for line in ("Around you now", "NPCs or minipets 24", "Enemies 38", "Allies 3",
                     "Summons 2", "Objects 5"):
            self.assertIn(line, ui.lines)
        self.assertNotIn("Events", ui.joined)  # Technical: kept in Details → Technical details.
        self.assertNotIn("Recording. Unknown values stay unknown.", ui.lines)
        ui = self.frame(recording_state(elapsed_ms=3_725_000))
        self.assertIn("[REC] Recording 1:02:05", ui.lines)
        ui = self.frame(recording_state(ready=False))
        self.assertIn("[..] Paused while the map loads", ui.lines)
        self.assertIn("stop", ui.buttons)

    def test_saving_has_no_primary_action(self):
        ui = self.frame(recording_state(recording=False, saving=True, message="Saving…"))
        self.assertIn("[...] Saving…", ui.lines)
        self.assertIn("Please keep the game open until saving ends.", ui.lines)
        self.assertEqual(ui.buttons, ["coverage", "details"])
        self.assertEqual(ui.lines.count("Saving…"), 0)
        ui = self.frame(recording_state(recording=False, saving=True), click="details")
        self.assertNotIn("legacy", ui.buttons)
        self.assertNotIn("mode", ui.buttons)

    def test_saved_locally_says_where_the_recording_goes(self):
        state = idle_state(last_saved=dict(path="private/path.json", status="complete"),
                           message="Saved locally.")
        shared = self.frame(dict(state, share_mode="on"))
        self.assertIn("Kept on this computer and shared with the GWWB owner.", shared.lines)
        ui = self.frame(state, click="details")
        self.assertIn("[OK] Saved locally", ui.lines)
        self.assertIn("Kept on this computer.", ui.lines)
        self.assertNotIn("Saved locally.", ui.lines)
        self.assertIn("Last recording  complete", ui.lines)
        self.assertNotIn("private", ui.joined)
        self.assertIn("start", ui.buttons)

    def test_failures_show_red_message_with_recovery_hint(self):
        message = "Recording stopped: the disk did not keep up. The saved part is incomplete."
        ui = self.frame(idle_state(error=True, message=message,
                                   last_saved=dict(path="x", status="partial")))
        self.assertIn("[!] Incomplete recording", ui.lines)
        red = [value for color, value in ui.colored if color[0] == 1.0 and color[1] < 0.6]
        self.assertIn("[!] Incomplete recording", red)
        self.assertIn("[!] " + message, red)
        self.assertEqual(ui.lines[ui.lines.index("[!] " + message) + 1], DEFAULT_HINT)
        self.assertIn("start", ui.buttons)
        ui = self.frame(idle_state(error=True, message="", hint="Restart the widget."))
        self.assertIn("[!] Something went wrong", ui.lines)
        self.assertIn("[!] The last action did not finish.", ui.lines)
        self.assertIn("Restart the widget.", ui.lines)
        ui = self.frame(idle_state(damaged=2))
        self.assertIn("[!] 2 damaged recordings set aside. See Details.", ui.lines)
        ui = self.frame(idle_state(message="Nothing was recorded. No file kept."))
        self.assertIn("Nothing was recorded. No file kept.", ui.lines)

    def test_simulation_is_labelled_and_mode_buttons_follow_source(self):
        ui = self.frame(idle_state(source="synthetic", map_name="Synthetic Glade"))
        self.assertIn("[SIM] Simulation · invented data, not your game", ui.lines)
        self.frame(idle_state(source="synthetic"), click="details")
        ui = self.frame(idle_state(source="synthetic"))
        self.assertNotIn("mode", ui.buttons)  # Folded under Technical details.
        self.frame(idle_state(source="synthetic"), click="technical")
        ui = self.frame(idle_state(source="synthetic"), ("live", None), click="mode")
        self.assertIn("Leave simulation", ui.labels)
        self.assertIn("Source  Simulation", ui.lines)
        ui = self.frame(idle_state(), ("simulation", None), click="mode")
        self.assertIn("Simulation mode", ui.labels)
        self.assertIn("Source  Py4GW Reforged", ui.lines)
        self.assertNotIn("[SIM] Simulation · invented data, not your game", ui.lines)
        self.frame(idle_state(), ("legacy", None), click="legacy")

    def test_narrow_window_wraps_rows_and_keeps_every_action(self):
        state = recording_state()
        self.frame(state, click="details")
        tiny = self.frame(state, width=100)
        narrow = self.frame(state, width=260)
        wide = self.frame(state, width=900)
        self.assertEqual(tiny.buttons, narrow.buttons)
        self.assertEqual(narrow.buttons, wide.buttons)
        self.assertEqual(tiny.buttons[0], "stop")
        self.assertEqual(tiny.joins, 0)
        self.assertLess(narrow.joins, wide.joins)
        self.assertEqual(wide.joins, len(COUNTS) - 1 + 1)  # Counts on one line, Coverage + Details.
        broken = FakeUI()
        broken.get_content_region_avail = lambda: None
        self.view.draw(broken, state)
        self.assertEqual(broken.joins, 0)

    def test_unknown_counts_are_dashes_not_zero(self):
        ui = self.frame(recording_state(visible={}, events=None))
        for label in COUNTS:
            self.assertIn(f"{label} {UNKNOWN}", ui.lines)
        self.assertNotIn("NPCs or minipets 0", ui.lines)
        ui = self.frame(recording_state(visible=dict(enemy=3, ally=None, npc_minipet=True)))
        self.assertIn("Enemies 3", ui.lines)
        self.assertIn(f"Allies {UNKNOWN}", ui.lines)
        self.assertIn(f"NPCs or minipets {UNKNOWN}", ui.lines)
        self.assertIn("Objects 0", ui.lines)  # A real sample counted every kind.
        self.view.show_details = self.view.show_technical = True
        ui = self.frame(recording_state(visible="corrupt", events=-1))
        self.assertIn(f"Enemies {UNKNOWN}", ui.lines)
        self.assertIn(f"Segments 2  ·  Maps visited 2  ·  Events {UNKNOWN}", ui.lines)

    def test_coverage_share_requires_a_denominator(self):
        for coverage in (None, 0.42, 42, "42%", dict(covered=18), dict(covered=18, total=0),
                         dict(covered=300, total=240), dict(covered=True, total=240),
                         dict(covered=-1, total=240)):
            self.assertEqual(coverage_label(coverage), "Coverage unknown", coverage)
        self.assertEqual(coverage_label(dict(covered=18, total=240)), "Coverage 18 of 240 cells (7%)")
        # Rounded down, never up.
        self.assertEqual(coverage_label(dict(covered=2, total=3, unit="floors")), "Coverage 2 of 3 floors (66%)")

    def test_details_are_off_by_default_and_toggle_locally(self):
        state = recording_state(damaged=1)
        ui = self.frame(state)
        self.assertEqual(ui.labels[-1], "Details")
        self.assertNotIn("Sampling every 500 ms", ui.lines)
        ui = self.frame(state, None, click="details")
        self.assertIn("Details", ui.labels)  # Caption follows on the next frame; content now.
        for line in ("Recovered after a crash 1  ·  Damaged, set aside 1", "Saved recordings 4",
                     "Recordings stay in %LOCALAPPDATA%/GWWB/sessions unless you share them below. GWWB itself uploads nothing."):
            self.assertIn(line, ui.lines)
        self.assertEqual(ui.labels[-1], "Technical details")
        self.assertNotIn("Sampling every 500 ms", ui.lines)  # Diagnostics stay folded.
        ui = self.frame(state, None, click="technical")
        for line in ("Source  Py4GW Reforged", "Map ID  430", "Sampling every 500 ms",
                     "Samples 545  ·  Tracks 96", "Segments 2  ·  Maps visited 2  ·  Events 1,284",
                     "Rows on disk 1,200  ·  Waiting to save 3", "Largest save backlog 12 rows",
                     "Slowest sample 4.2 ms  ·  Slowest write 18.0 ms"):
            self.assertIn(line, ui.lines)
        self.assertIn("Last sample by kind  self 1, ally 2, neutral 1, enemy 38, spirit_pet 1, "
                      "minion 1, npc_minipet 24, gadget 4, item 1", ui.lines)
        self.assertNotIn("legacy", ui.buttons)  # Not while recording.
        self.assertNotIn("mode", ui.buttons)
        ui = self.frame(state)
        self.assertIn("Sampling every 500 ms", ui.lines)  # Stays open across frames.
        self.assertIn("Hide details", ui.labels)
        self.assertEqual(ui.labels[-1], "Hide technical details")
        ui = self.frame(state, click="details")
        self.assertNotIn("Sampling every 500 ms", ui.lines)
        self.assertFalse(self.view.show_details)

    def test_button_ids_are_unique_stable_and_suffixed(self):
        seen = {}
        states = (idle_state(), idle_state(source="synthetic"), recording_state(),
                  recording_state(recording=False, saving=True), idle_state(error=True), {})
        for state in states:
            for opened in (False, True):
                self.view.show_details = self.view.show_technical = opened
                ui = self.frame(state)
                for caption, key in zip(ui.labels, ui.buttons):
                    seen.setdefault(key, set()).add(caption)
        self.assertEqual(set(seen), {"start", "stop", "coverage", "details", "technical", "legacy", "mode"})
        self.assertEqual(seen["start"], {"Start Recording"})
        self.assertEqual(seen["stop"], {"Stop & Save"})

    def test_minimal_or_malformed_state_never_raises(self):
        for state in ({}, None, [], dict(recording="yes", saving=1, visible=[1], maps="x",
                      elapsed_ms=-5, interval_ms=float("nan"), slowest_write_ms="slow",
                      last_saved="done", source=7, message=b"bytes", error=1, coverage=[]),
                      dict(recording=True), dict(saving=True), dict(error=True)):
            for opened in (False, True):
                self.view.show_details = self.view.show_technical = opened
                ui = FakeUI(width=260)
                self.view.draw(ui, state)
                self.assertEqual(ui.windows, ["begin", "end"])
                self.assertTrue(ui.lines)
        ui = FakeUI()
        self.view.show_details = self.view.show_technical = True
        self.view.draw(ui, {})
        self.assertIn("Map unknown", ui.lines)
        self.assertIn("[..] Waiting for map", ui.lines)
        self.assertIn(f"Source  {UNKNOWN}", ui.lines)
        self.assertIn(f"Sampling every {UNKNOWN} ms", ui.lines)
        self.assertIn(f"Saved recordings {UNKNOWN}", ui.lines)
        self.assertNotIn("0", re.findall(r"\b\d+\b", ui.joined))
        ui = FakeUI()
        self.view.draw(ui, dict(recording=True))
        self.assertIn("[REC] Recording", ui.lines)
        self.assertIn("stop", ui.buttons)

    def test_collapsed_window_and_failed_host_call_are_balanced(self):
        ui = self.frame(recording_state(), visible=False, click="stop")
        self.assertEqual(ui.lines + ui.buttons, [])
        ui = FakeUI()
        ui.text = lambda value: 1 / 0
        with self.assertRaises(ZeroDivisionError):
            self.view.draw(ui, recording_state())
        self.assertEqual(ui.windows, ["begin", "end"])

    @unittest.skipUnless(STUBS.is_file(), "PyImGui stubs not available")
    def test_view_calls_exist_in_host_stubs(self):
        declared = set(re.findall(r"^def (\w+)\(", STUBS.read_text(encoding="utf-8"), re.M))
        self.assertLessEqual(set(FakeUI.CALLS), declared)

    def test_renders_real_recorder_states(self):
        from gwwb_world.world_recorder import WorldRecorder
        from gwwb_world.world_synthetic import SyntheticWorld

        clock = dict(ms=0)
        with tempfile.TemporaryDirectory() as home:
            recorder = WorldRecorder(SyntheticWorld(lambda: clock["ms"]), home,
                                     clock=lambda: clock["ms"] / 1000, sync=False)
            try:
                recorder.tick()
                ui = self.frame(recorder.state())
                self.assertIn("[SIM] Simulation · invented data, not your game", ui.lines)
                self.assertIn("Synthetic Glade", ui.lines)
                self.assertIn("[ ] Ready", ui.lines)
                recorder.start()
                for t in range(500, 2500, 500):
                    clock["ms"] = t
                    recorder.tick()
                ui = self.frame(recorder.state(), ("stop", None), click="stop")
                self.assertIn("[REC] Recording 00:02", ui.lines)
                self.assertFalse(any(line.endswith(UNKNOWN) for line in ui.lines
                                     if line.startswith(COUNTS)))
                recorder.stop()
                ui = self.frame(recorder.state())
                self.assertNotIn("start", ui.buttons)
                while recorder.saving is not None:
                    recorder.saving.result(timeout=10)
                    recorder.tick()
                ui = self.frame(recorder.state())
                self.assertIn("[OK] Saved locally", ui.lines)
            finally:
                recorder.close()


if __name__ == "__main__":
    unittest.main()
