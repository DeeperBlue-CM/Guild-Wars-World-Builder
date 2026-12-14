"""World Recorder application: lifecycle, source choice and the legacy notebook.

Inside Py4GW Reforged the live source is the default. Simulation is an explicit
choice stored in a local preference file. Recording only starts on the user's
Start Recording click. Nothing is uploaded or shared.
"""
import importlib
import json
from pathlib import Path

from .board import _publish, _read
from .world_recorder import RecorderBusy, WorldRecorder

PREFERENCES = "recorder.json"
_MESSAGES = {
    "host": "Py4GW is not available. Simulation only.",
    "busy": "Another GWWB window is already recording here. Close it first.",
    "storage": "The local folder is unavailable. Check the disk.",
}


def _preferences(home):
    try:
        raw = _read(home / PREFERENCES, 4096)
        value = json.loads(raw) if raw else {}
        if type(value) is dict and value.get("mode") in ("live", "simulation"):
            return value
    except (OSError, ValueError):
        pass
    return {}


def _save_preferences(home, value):
    path = home / PREFERENCES
    try:
        if path.exists():
            path.unlink()
        _publish(path, json.dumps(value, sort_keys=True).encode("ascii"))
    except OSError:
        pass


def _local_names(home):
    try:
        raw = _read(home / "settings.json", 1024 * 1024)
        config = json.loads(raw.decode("utf-8-sig")) if raw else {}
        return config.get("local_names") is True and config.get("source") == "py4gw-reforged"
    except (OSError, ValueError, AttributeError):
        return False


def _native(host, name):
    module = getattr(host, name, None)
    if module is None:
        try:
            module = importlib.import_module(name)
        except ImportError:
            module = None
    return module


def live_source(home):
    """Build the Reforged world source. Raises ImportError outside the host."""
    import Py4GWCoreLib as host
    from .reforged_events import ReforgedEvents
    from .world_reforged import ReforgedWorld
    system = _native(host, "PySystem")
    events = ReforgedEvents.from_host(_native(host, "PyAgentEvents"), system)
    skillbar = getattr(_native(host, "PySkillbar"), "Skillbar", None)
    party = getattr(_native(host, "PyParty"), "PyParty", None)
    return ReforgedWorld(host.Map, host.AgentArray, host.Agent, native_agent=_native(host, "PyAgent"),
                         skillbar=skillbar, party=party, events=events, item_api=_native(host, "PyItem"),
                         effects=getattr(host, "Effects", None), skill=getattr(host, "Skill", None),
                         system=system, local_names=_local_names(home))


class _Clock:
    """Wall clock for the synthetic world, shared with the recorder."""

    def __init__(self):
        import time
        self._time = time.monotonic
        self.origin = self._time()

    def elapsed(self):
        return int((self._time() - self.origin) * 1000)


def simulation_source():
    from .world_synthetic import SyntheticWorld
    return SyntheticWorld(_Clock().elapsed, restart_on_session=True)


class WorldApp:
    def __init__(self, home, *, live_factory=live_source, legacy_factory=None):
        from .world_view import WorldView
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.live_factory = live_factory
        self.legacy_factory = legacy_factory
        self.view = WorldView()
        self.actions = []
        self.legacy = None
        self.notice = ""
        self.recorder = None
        self.live_available = True
        mode = _preferences(self.home).get("mode", "live")
        self._open(mode)
        self.snapshot = self._state()

    def _open(self, mode):
        source = None
        if mode == "live":
            try:
                source = self.live_factory(self.home)
            except Exception:
                self.live_available = False
                self.notice = _MESSAGES["host"]
        if source is None:
            source = simulation_source()
        try:
            self.recorder = WorldRecorder(source, self.home)
        except RecorderBusy:
            self.recorder = None
            self.notice = _MESSAGES["busy"]
        except (OSError, ValueError):
            self.recorder = None
            self.notice = _MESSAGES["storage"]

    def _switch(self, mode):
        recorder = self.recorder
        if recorder is not None and (recorder.recording or recorder.saving is not None):
            return
        if recorder is not None:
            recorder.close()
        self.recorder = None
        self.notice = ""
        _save_preferences(self.home, {"mode": mode})
        self._open(mode)

    def open_legacy(self):
        """Open the legacy visit-plan notebook if it is closed; return it or None."""
        if self.legacy is None:
            self._toggle_legacy()
        return self.legacy

    def _close_legacy(self):
        legacy = self.legacy
        try:
            legacy.controller.close()
        except Exception:
            # Keep the notebook, its lock and its pending work for a retry.
            legacy.actions.clear()
            legacy.controller._notice("Local save failed. Check the disk, then try again.", True)
            legacy.snapshot = legacy.controller.state()
            raise
        self.legacy = None

    def _toggle_legacy(self):
        if self.legacy is not None:
            try:
                self._close_legacy()
            except Exception:
                self.notice = "Legacy visit plans are still saving. Try again."
            return
        if self.legacy_factory is None:
            return
        try:
            self.legacy = self.legacy_factory(self.home)
        except Exception:
            self.notice = "Legacy visit plans are unavailable. See widget-status.json."

    def update(self):
        if self.legacy is not None:
            # The notebook keeps its own error handling. Isolated so that a
            # recorder fault never stops a legacy save, and the reverse.
            try:
                self.legacy.update()
            except Exception:
                self.notice = "Legacy visit plans stopped responding. Close and reopen them."
        try:
            if self.recorder is not None:
                self.recorder.tick()
            while self.actions:
                action = self.actions.pop(0)
                recorder = self.recorder
                if action == "start" and recorder is not None:
                    recorder.start()
                elif action == "stop" and recorder is not None:
                    recorder.stop()
                elif action in ("simulation", "live"):
                    self._switch(action)
                elif action == "legacy":
                    self._toggle_legacy()
                elif action == "coverage":
                    self.notice = ("Run tools/py4gw/coverage_map.py on your saved sessions to open the "
                                   "coverage map. In-game map overlay is planned.")
        except Exception:
            self.actions.clear()
            if self.recorder is not None:
                self.recorder._notice("Action interrupted. Check the disk and the source.", True)
        self.snapshot = self._state()

    def _state(self):
        state = self.recorder.state() if self.recorder is not None else dict(
            source="unavailable", recording=False, saving=False, message="", error=True)
        if self.notice:
            state["message"] = (state.get("message") + " " if state.get("message") else "") + self.notice
        state.update(legacy_open=self.legacy is not None, live_available=self.live_available)
        return state

    def draw(self, ui):
        ui.set_next_window_size(320, 300, 4)  # ImGuiCond_FirstUseEver
        action = self.view.draw(ui, self.snapshot)
        if action and len(self.actions) < 4:
            self.actions.append(action[0] if type(action) is tuple else action)
        if self.legacy is not None:
            self.legacy.draw(ui)

    def close(self):
        """Close everything. Raises, keeping what failed, when a save cannot finish."""
        if self.legacy is not None:
            self._close_legacy()
        if self.recorder is not None:
            self.recorder.close()
