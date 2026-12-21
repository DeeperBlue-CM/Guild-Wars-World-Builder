"""English World Recorder view. Pure rendering of WorldRecorder.state().

The host supplies PyImGui as ``ui``. draw() returns at most one action tuple;
the widget runs it later from the host update loop, never during rendering.
Only the Details toggle is kept here, as presentation state.
"""

import math

_TEAL = (0.43, 0.90, 0.80, 1.0)
_GOLD = (1.0, 0.81, 0.43, 1.0)
_RED = (1.0, 0.54, 0.50, 1.0)
_BLUE = (0.62, 0.80, 1.0, 1.0)

UNKNOWN = "—"
TITLE = "GWWB — World Recorder##gwwb-world-recorder"

# Layout estimate for wrapping. Deliberately generous so rows break early
# rather than overflow: ~8 px per glyph, button frame padding, item spacing.
_CHAR_PX = 8.0
_BUTTON_PAD_PX = 12.0
_GAP_PX = 8.0

# Groups of WorldRecorder track kinds shown in the main view, in order.
GROUPS = (
    ("NPCs or minipets", ("npc_minipet",)),
    ("Enemies", ("enemy",)),
    ("Allies", ("ally", "neutral")),
    ("Summons", ("spirit_pet", "minion")),
    ("Objects", ("gadget", "item")),
)
KINDS = ("self", "ally", "neutral", "enemy", "spirit_pet", "minion", "npc_minipet", "gadget", "item")

DEFAULT_HINT = ("What was already saved stays on this computer. Check free disk space, "
                "then press Start Recording to try again. An unfinished recording is "
                "recovered automatically the next time the widget starts.")


# Defensive readers: a missing or malformed value is unknown, never zero. ----

def _count(value):
    return value if type(value) is int and value >= 0 else None


def _number(value):
    if type(value) in (int, float) and math.isfinite(value) and value >= 0:
        return value
    return None


def _text(value, limit=512):
    if type(value) is str and value.strip() and value.isprintable() and len(value) <= limit:
        return value.strip()
    return None


def _fmt(value):
    return UNKNOWN if value is None else f"{value:,}"


SHARE_DISCLOSURE = (
    "Each recording saved from now on is copied to that folder, with its map decor and start times. "
    "Your sync client then sends it to the owner.",
    "It holds positions, map ids, model ids, professions and levels of you, your party, NPCs, enemies, "
    "summons and objects every 500 ms, your skill bar, attributes and target, combat events, and the UTC "
    "minute each part started, plus your quest log (quest ids, their state and the maps they name) and "
    "your mission progress, to learn which quests change a map.",
    "It holds no character, account or guild name, no chat and no other player. Recordings saved before "
    "now are never sent.",
    "You can pause at any time, and withdraw the files this computer put in the folder.",
)


def _ms(value):
    value = _number(value)
    return UNKNOWN if value is None else f"{value:,.1f} ms"


def _clock(ms):
    ms = _count(ms)
    if ms is None:
        return None
    minutes, seconds = divmod(ms // 1000, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"


def map_label(state):
    name = _text(state.get("map_name"), 128)
    if name:
        return name
    map_id = _count(state.get("current_map"))
    return f"Map {map_id}" if map_id is not None else "Map unknown"


def group_counts(visible, sampled=None):
    """Counts from the last sample, or None per group when there is no sample.

    An empty dict means no sample in the current span: unknown, not zero, unless
    the recorder states sampled=True (a real sample that saw nothing). Once a
    sample exists every kind was counted, so an absent kind is a true zero.
    """
    if type(visible) is not dict or not (visible or sampled is True):
        return [(label, None) for label, _ in GROUPS]
    result = []
    for label, kinds in GROUPS:
        values = [visible.get(kind, 0) for kind in kinds]
        values = [_count(v) for v in values]
        result.append((label, None if None in values else sum(values)))
    return result


def coverage_label(coverage):
    """A share is shown only with an explicit, consistent denominator."""
    if type(coverage) is dict:
        covered, total = _count(coverage.get("covered")), _count(coverage.get("total"))
        unit = _text(coverage.get("unit"), 24) or "cells"
        if covered is not None and total and covered <= total:
            return f"Coverage {covered:,} of {total:,} {unit} ({covered * 100 // total}%)"
    return "Coverage unknown"


def status(state):
    """(key, marker, label, color). Markers keep the state legible without color."""
    if state.get("saving") is True:
        return "saving", "[...]", "Saving…", _GOLD
    if state.get("recording") is True:
        clock = _clock(state.get("elapsed_ms"))
        return "recording", "[REC]", "Recording " + clock if clock else "Recording", _TEAL
    if state.get("busy") is True and state.get("error") is not True:
        return "busy", "[..]", "Waiting for the recordings folder", _GOLD
    if state.get("error") is True:
        saved = state.get("last_saved")
        partial = type(saved) is dict and saved.get("status") == "partial"
        message = (_text(state.get("message")) or "").lower()
        if partial or "incomplete" in message:
            return "incomplete", "[!]", "Incomplete recording", _RED
        return "problem", "[!]", "Something went wrong", _RED
    if state.get("ready") is not True or _count(state.get("current_map")) is None:
        return "waiting", "[..]", "Waiting for map", _GOLD
    saved = state.get("last_saved")
    if type(saved) is dict and saved.get("status") == "complete":
        return "saved", "[OK]", "Saved locally", _TEAL
    return "ready", "[ ]", "Ready", _BLUE


def _same(a, b):
    def norm(s):
        return s.lower().rstrip(".…! ").strip()
    return norm(a) == norm(b)


class _Row:
    """Flow layout: join items on one line while they fit the available width."""

    def __init__(self, ui, width):
        self.ui, self.width, self.used = ui, width, None

    def place(self, estimate):
        if self.used is not None and self.used + _GAP_PX + estimate <= self.width:
            self.ui.same_line()
            self.used += _GAP_PX + estimate
        else:
            self.used = estimate


def _text_px(label):
    return len(label.split("##")[0]) * _CHAR_PX


def _button_px(label):
    return _text_px(label) + _BUTTON_PAD_PX


class WorldView:
    """Keeps only the Details toggle across frames."""

    def __init__(self):
        self.show_details = False
        self.show_technical = False   # Diagnostics for developers, folded inside Details.
        self.share_text = ""          # The folder path being typed, kept across frames.
        self.confirm_withdraw = False

    def draw(self, ui, state):
        state = state if type(state) is dict else {}
        visible = ui.begin(TITLE)
        try:
            if not visible:
                return None
            width = self._width(ui)
            clicked = []

            def button(label, action):
                pressed = ui.button(label)
                if pressed and not clicked:
                    clicked.append(action)
                return pressed

            self._header(ui, state)
            key = status(state)[0]
            self._body(ui, state, key, width)

            # Primary action, directly under the status and counts.
            ui.spacing()
            if key == "saving":
                ui.text_wrapped("Please keep the game open until saving ends.")
            elif state.get("recording") is True:
                button("Stop & Save##stop", ("stop", None))
            else:
                button("Start Recording##start", ("start", None))

            row = _Row(ui, width)
            row.place(_button_px("Coverage Map##coverage"))
            button("Coverage Map##coverage", ("coverage", None))
            if state.get("overlay_available") is True:
                layer = "Map layer: On##map_layer" if state.get("overlay_enabled") is True else "Map layer: Off##map_layer"
                row.place(_button_px(layer))
                button(layer, ("map_layer", None))
            details = "Hide details##details" if self.show_details else "Details##details"
            row.place(_button_px(details))
            if ui.button(details):
                self.show_details = not self.show_details
            self._map_layer(ui, state, width)
            if state.get("build_changed") is True:
                ui.text_colored(_GOLD, "[!] The widget files were updated. Disable and enable the widget "
                                       "to use them.")

            if self.show_details:
                ui.separator()
                self._details(ui, state)
                self._share(ui, state, button)
                ui.separator()
                technical = "Hide technical details##technical" if self.show_technical else "Technical details##technical"
                if ui.button(technical):
                    self.show_technical = not self.show_technical
                if self.show_technical:
                    self._technical(ui, state, button)
            return clicked[0] if clicked else None
        finally:
            ui.end()

    def _share(self, ui, state, button):
        """Details → Share recordings (ADR 0006). Off until the tester agrees."""
        mode = state.get("share_mode")
        if mode not in ("off", "checked", "renew", "on", "paused"):
            return
        ui.separator()
        ui.text("Share recordings")
        message = state.get("share_message")
        if mode == "off":
            ui.text_wrapped("Off. Your recordings stay on this computer. To send new recordings to the GWWB "
                            "owner, paste the path of the synced folder they shared with you "
                            "(Google Drive, OneDrive or Dropbox).")
            self.share_text = ui.input_text("Shared folder##share_folder", self.share_text)
            button("Check folder##share_check", ("share_check", self.share_text))
        elif mode == "checked":
            for line in SHARE_DISCLOSURE:
                ui.text_wrapped(line)
            button("I agree: share new recordings##share_agree", ("share_agree", None))
            ui.same_line()
            button("Cancel##share_cancel", ("share_cancel", None))
        elif mode == "renew" and not self.confirm_withdraw:
            ui.text_colored(_GOLD, "[!] Sharing is stopped: GWWB now shares more than you agreed to. "
                                   "Read the list, then agree again to keep sharing.")
            for line in SHARE_DISCLOSURE:
                ui.text_wrapped(line)
            button("I agree: share new recordings##share_renew", ("share_renew", None))
            ui.same_line()
            if ui.button("Withdraw shared recordings##share_withdraw"):
                self.confirm_withdraw = True
        else:
            sent, waiting = _count(state.get("share_sent")), _count(state.get("share_waiting"))
            if mode == "on":
                ui.text_wrapped(f"On. Recordings shared {_fmt(sent)}  ·  waiting {_fmt(waiting)}. "
                                "Only recordings saved after you agreed are sent.")
            else:
                ui.text_wrapped(f"Paused. Recordings shared {_fmt(sent)}. Recordings saved while paused "
                                "are never sent.")
            error = state.get("share_error")
            if type(error) is str and error:
                ui.text_colored(_GOLD, "[!] " + error)
            if self.confirm_withdraw:
                files = _count(state.get("share_files"))
                ui.text_colored(_GOLD, f"Delete the {_fmt(files)} files this computer put in the shared folder? "
                                       "Copies the owner already collected are not affected.")
                if button("Yes, withdraw##share_withdraw_yes", ("share_withdraw", None)):
                    self.confirm_withdraw = False
                ui.same_line()
                if ui.button("Keep them##share_withdraw_no"):
                    self.confirm_withdraw = False
            else:
                if mode == "on":
                    button("Pause sharing##share_pause", ("share_pause", None))
                else:
                    button("Resume sharing##share_resume", ("share_resume", None))
                ui.same_line()
                if ui.button("Withdraw shared recordings##share_withdraw"):
                    self.confirm_withdraw = True
        if type(message) is str and message:
            ui.text_wrapped(message)

    @staticmethod
    def _map_layer(ui, state, width):
        message = _text(state.get("overlay_message"))
        if message and state.get("overlay_available") is True:
            ui.text_colored(_GOLD, "[!] " + message)
            return
        if state.get("overlay_enabled") is not True:
            return
        ui.text_wrapped("On the mission map (U):")
        row = _Row(ui, width)
        for color, label in ((_TEAL, "[#] walked"), (_BLUE, "[.] compass range"), (_GOLD, "[+] new")):
            row.place(_text_px(label))
            ui.text_colored(color, label)
        if state.get("overlay_loading") is True:
            ui.text_colored(_GOLD, "[..] Reading your recordings of this map")

    @staticmethod
    def _width(ui):
        try:
            avail = ui.get_content_region_avail()
            width = _number(avail[0])
        except (TypeError, IndexError):
            width = None
        return 0.0 if width is None else float(width)

    @staticmethod
    def _header(ui, state):
        if state.get("source") == "synthetic":
            ui.text_colored(_GOLD, "[SIM] Simulation · invented data, not your game")
        ui.text_wrapped(map_label(state))
        _, marker, label, color = status(state)
        ui.text_colored(color, f"{marker} {label}")

    def _body(self, ui, state, key, width):
        recording = state.get("recording") is True
        if key == "waiting":
            ui.text_wrapped("Recording begins once a map has loaded.")
        elif recording and (state.get("ready") is not True or _count(state.get("current_map")) is None):
            ui.text_colored(_GOLD, "[..] Paused while the map loads")
        if key == "saved":
            if state.get("share_mode") == "on":
                ui.text_wrapped("Kept on this computer and shared with the GWWB owner.")
            else:
                ui.text_wrapped("Kept on this computer.")

        if state.get("error") is True:
            message = _text(state.get("message")) or "The last action did not finish."
            ui.text_colored(_RED, "[!] " + message)
            ui.text_wrapped(_text(state.get("hint")) or DEFAULT_HINT)
        elif not recording and key != "saving":
            message = _text(state.get("message"))
            if message and not _same(message, status(state)[2]):
                ui.text_wrapped(message)

        damaged = _count(state.get("damaged"))
        if damaged:
            noun = "recording" if damaged == 1 else "recordings"
            ui.text_colored(_GOLD, f"[!] {damaged} damaged {noun} set aside. See Details.")

        if recording or key == "saving":
            ui.text("Around you now")
            row = _Row(ui, width)
            for label, value in group_counts(state.get("visible"), state.get("sampled")):
                item = f"{label} {_fmt(value)}"
                row.place(_text_px(item))
                ui.text(item)
        else:
            ui.text_wrapped("Press Start Recording, play normally, then Stop & Save.")

    @staticmethod
    def _details(ui, state):
        """What a player needs: their recordings, this widget's version, host gaps."""
        ui.text(f"Saved recordings {_fmt(_count(state.get('sessions')))}")
        saved = state.get("last_saved")
        if type(saved) is dict and saved.get("status") in ("complete", "partial"):
            ui.text("Last recording  " + ("complete" if saved["status"] == "complete" else "incomplete"))
        recovered, damaged = _count(state.get("recovered")), _count(state.get("damaged"))
        if recovered or damaged:
            ui.text_wrapped(f"Recovered after a crash {_fmt(recovered)}  ·  Damaged, set aside {_fmt(damaged)}")
        ui.text_wrapped("Recordings stay in %LOCALAPPDATA%/GWWB/sessions unless you share them below. "
                        "GWWB itself uploads nothing.")
        missing = state.get("host_missing")
        if type(missing) is list and missing:
            ui.text_wrapped("Not available on this Py4GW, recorded as unknown: "
                            + ", ".join(str(m) for m in missing) + ".")
        build = state.get("build_id")
        loaded = state.get("build_loaded")
        ui.text(f"Widget build {build if type(build) is str else UNKNOWN}"
                f"  ·  loaded {loaded if type(loaded) is str else UNKNOWN}")

    @staticmethod
    def _technical(ui, state, button):
        """Diagnostics for field tests and bug reports."""
        source = state.get("source")
        if source == "synthetic":
            ui.text("Source  Simulation")
        elif source == "py4gw-reforged":
            ui.text("Source  Py4GW Reforged")
        else:
            ui.text(f"Source  {UNKNOWN}")
        map_id = _count(state.get("current_map"))
        ui.text(f"Map ID  {_fmt(map_id)}")
        interval = _count(state.get("interval_ms"))
        ui.text(f"Sampling every {_fmt(interval)} ms")
        ui.text(f"Samples {_fmt(_count(state.get('frames')))}  ·  Tracks {_fmt(_count(state.get('tracks')))}")
        maps = state.get("maps")
        visited = len(maps) if type(maps) is list else None
        ui.text_wrapped(f"Segments {_fmt(_count(state.get('spans')))}  ·  Maps visited {_fmt(visited)}"
                        f"  ·  Events {_fmt(_count(state.get('events')))}")
        ui.text_wrapped(f"Rows on disk {_fmt(_count(state.get('durable')))}  ·  "
                        f"Waiting to save {_fmt(_count(state.get('unsynced')))}")
        ui.text_wrapped(f"Largest save backlog {_fmt(_count(state.get('peak_queue')))} rows")
        ui.text_wrapped(f"Slowest sample {_ms(state.get('slowest_sample_ms'))}  ·  "
                        f"Slowest write {_ms(state.get('slowest_write_ms'))}")
        incomplete = _count(state.get("incomplete"))
        if incomplete:
            ui.text_wrapped(f"Incomplete host reads skipped {incomplete:,}. Tracks were kept across them.")
        decor = _count(state.get("decor_maps"))
        if source == "py4gw-reforged" or decor or _count(state.get("decor_failed")):
            ui.text_wrapped(f"Map decor saved for {_fmt(decor)} maps  ·  {_fmt(_count(state.get('decor_props')))} props"
                            f"  ·  slowest read {_ms(state.get('decor_slowest_ms'))}")
            failed = _count(state.get("decor_failed"))
            if failed:
                ui.text_colored(_GOLD, f"[!] Map decor not saved for {failed} maps. The recording is not affected.")
        if "quest_records" in state:
            ui.text_wrapped(f"Quest context saved {_fmt(_count(state.get('quest_records')))}  ·  "
                            f"quests for this map {_fmt(_count(state.get('quest_here')))}  ·  "
                            f"slowest read {_ms(state.get('quest_slowest_ms'))}")
            failed = _count(state.get("quest_failed"))
            if failed:
                ui.text_colored(_GOLD, f"[!] Quest context not saved {failed} times. The recording is not affected.")
        if state.get("overlay_available") is True:
            walked, compass = _count(state.get("overlay_walked")), _count(state.get("overlay_compass"))
            ui.text_wrapped(f"Map layer  {_fmt(walked)} walked · {_fmt(compass)} compass · "
                            f"{_fmt(_count(state.get('overlay_new')))} new cells, from "
                            f"{_fmt(_count(state.get('overlay_sessions')))} recordings")
            ui.text_wrapped(f"Map layer read {_ms(state.get('overlay_read_ms'))}  ·  "
                            f"slowest draw {_ms(state.get('overlay_draw_ms'))}  ·  "
                            f"{_fmt(_count(state.get('overlay_rects')))} shapes")
            skipped = _count(state.get("overlay_skipped"))
            if skipped:
                ui.text_colored(_GOLD, f"[!] {skipped} recordings could not be read for the map layer.")
            if state.get("overlay_truncated") is True:
                ui.text_colored(_GOLD, "[!] The map layer is too detailed and shows only part of this map.")
        ui.text_wrapped(f"Recovered after a crash {_fmt(_count(state.get('recovered')))}  ·  "
                        f"Damaged, set aside {_fmt(_count(state.get('damaged')))}")
        visible = state.get("visible")
        if type(visible) is dict and visible:
            parts = [f"{kind} {_fmt(_count(visible.get(kind, 0)))}" for kind in KINDS]
            ui.text_wrapped("Last sample by kind  " + ", ".join(parts))
        else:
            ui.text_wrapped(f"Last sample by kind  {UNKNOWN}")
        if state.get("recording") is not True and state.get("saving") is not True:
            ui.spacing()
            button("Legacy visit plans##legacy", ("legacy", None))
            if source == "synthetic":
                button("Leave simulation##mode", ("live", None))
            else:
                button("Simulation mode##mode", ("simulation", None))
