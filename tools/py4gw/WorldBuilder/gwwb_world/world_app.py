"""World Recorder application: lifecycle, source choice and the legacy notebook.

Inside Py4GW Reforged the live source is the default. Simulation is an explicit
choice stored in a local preference file. Recording only starts on the user's
Start Recording click. Nothing is uploaded or shared.
"""
from concurrent.futures import ThreadPoolExecutor
import importlib
import json
import os
from pathlib import Path
import time

from .board import _publish, _read
from .build import Build
from .world_recorder import RecorderBusy, WorldRecorder

PREFERENCES = "recorder.json"
_MESSAGES = {
    "host": "Py4GW is not available. Simulation only.",
    "host_old": "This Py4GW version lacks what GWWB needs to record ({missing}). Simulation only. "
                "Update Py4GW, then disable and enable the widget.",
    "busy": "Another GWWB window is already recording here. Close it first.",
    "storage": "The local folder is unavailable. Check the disk.",
    "coverage_busy": "The coverage map is still being built.",
    "coverage_start": "Building the coverage map from your saved recordings…",
    "coverage_empty": "No saved recording yet. Record, press Stop & Save, then open the coverage map.",
    "coverage_failed": "The coverage map could not be written. Check the disk, then try again.",
    "coverage_saved": "Coverage map saved in %LOCALAPPDATA%/GWWB/coverage. Open coverage-map.html in a browser.",
}
COVERAGE_FOLDER = "coverage"


def open_file(path):
    """Open a local file with the default program. Raises when that is not possible."""
    if os.name == "nt":
        os.startfile(str(path))  # noqa: S606 - a local page the user asked to open.
        return
    import webbrowser
    if not webbrowser.open(Path(path).resolve().as_uri()):
        raise OSError("No browser")


def _preferences(home):
    """Known, valid keys only: a damaged file means the defaults."""
    try:
        raw = _read(home / PREFERENCES, 4096)
        value = json.loads(raw) if raw else {}
    except (OSError, ValueError):
        return {}
    result = {}
    if type(value) is dict:
        if value.get("mode") in ("live", "simulation"):
            result["mode"] = value["mode"]
        if type(value.get("map_layer")) is bool:
            result["map_layer"] = value["map_layer"]
    return result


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


# Host calls the live source cannot record without, by feature. Checked at start
# so an incompatible Py4GW says what is missing instead of recording nothing.
REQUIRED = {
    "map state": ("Map", ("IsMapReady", "IsMapLoading", "GetMapID", "GetInstanceUptime")),
    "agent lists": ("AgentArray", ("GetAllyArray", "GetNeutralArray", "GetEnemyArray", "GetSpiritPetArray",
                                   "GetMinionArray", "GetNPCMinipetArray")),
    "agent records": ("Agent", ("GetAgentByID", "GetLivingAgentByID", "GetModelID")),
}
# Recorded as unknown when absent: the recording still works.
OPTIONAL = {
    "your character": ("PyAgent", "get_controlled_character_id"),
    "combat events": ("PyAgentEvents", "peek_events"),
    "skill bar": ("PySkillbar", "Skillbar"),
    "party roles": ("PyParty", "PyParty"),
    "map decor": ("PyMap", None),
    "event clock": ("PySystem", "get_tick_count64"),
    "quest log": ("PyQuest", "PyQuest"),
}


class HostIncompatible(ImportError):
    def __init__(self, missing):
        super().__init__("Incompatible host")
        self.missing = missing


def host_gaps(host):
    """(missing required features, missing optional features), as feature names only."""
    required = sorted(feature for feature, (owner, names) in REQUIRED.items()
                      if not all(callable(getattr(getattr(host, owner, None), name, None)) for name in names))
    optional = []
    for feature, (module, name) in OPTIONAL.items():
        found = _native(host, module)
        if found is None or (name is not None and getattr(found, name, None) is None):
            optional.append(feature)
    return required, sorted(optional)


def live_source(home):
    """Build the Reforged world source. Raises ImportError outside the host."""
    import Py4GWCoreLib as host
    required, optional = host_gaps(host)
    if required:
        raise HostIncompatible(required)
    from .reforged_events import ReforgedEvents
    from .world_reforged import ReforgedWorld
    system = _native(host, "PySystem")
    events = ReforgedEvents.from_host(_native(host, "PyAgentEvents"), system)
    from .world_context import refresh_from_host
    from .world_progress import HostProgress
    from .world_props import HostProps
    skillbar = getattr(_native(host, "PySkillbar"), "Skillbar", None)
    party = getattr(_native(host, "PyParty"), "PyParty", None)
    world = ReforgedWorld(host.Map, host.AgentArray, host.Agent, native_agent=_native(host, "PyAgent"),
                          skillbar=skillbar, party=party, events=events, item_api=_native(host, "PyItem"),
                          effects=getattr(host, "Effects", None), skill=getattr(host, "Skill", None),
                          system=system, local_names=_local_names(home),
                          props=HostProps.from_host(_native(host, "PyMap")), utc=time.time,
                          progress=HostProgress.from_host(host))
    # Festival map variants, as the host lists them, for offline seasonal context.
    refresh_from_host(home, world.map_name)
    world.host_missing = optional
    return world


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


def host_painter():
    """The Py4GW mission map painter. Raises outside the host."""
    from .world_overlay_host import MissionMapPainter
    return MissionMapPainter.from_host()


class WorldApp:
    def __init__(self, home, *, live_factory=live_source, legacy_factory=None, opener=open_file,
                 painter_factory=host_painter):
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
        self.opener = opener
        self._coverage_pool = None
        self._coverage_job = None
        self.painter_factory = painter_factory
        self.overlay = None
        try:
            self.build = Build()
        except Exception:
            self.build = None  # Details then shows the build as unknown.
        try:
            from .world_share import Share
            self.share = Share(self.home)
        except Exception:
            self.share = None  # Sharing stays off; recording is unaffected.
        self._saved_seen = None
        mode = _preferences(self.home).get("mode", "live")
        self._open(mode)
        self.snapshot = self._state()

    def _open(self, mode):
        source = None
        if mode == "live":
            try:
                source = self.live_factory(self.home)
            except HostIncompatible as exc:
                self.live_available = False
                self.notice = _MESSAGES["host_old"].format(missing=", ".join(exc.missing))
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
        self._open_overlay(source)

    def _open_overlay(self, source):
        """Mission map layer: in game only, never for the simulation."""
        from .world_overlay import ExplorationOverlay
        painter = None
        if getattr(source, "source", None) == "py4gw-reforged" and self.painter_factory is not None:
            try:
                painter = self.painter_factory()
            except Exception:
                painter = None
        enabled = _preferences(self.home).get("map_layer", True)
        root = self._sessions_root()
        cache = self.home / "cache" / "map-layer" / root.name
        self.overlay = ExplorationOverlay(root, painter, enabled=enabled, cache_dir=cache)

    def _switch(self, mode):
        recorder = self.recorder
        if recorder is not None and (recorder.recording or recorder.saving is not None):
            return
        if recorder is not None:
            recorder.close()
        self.recorder = None
        self.notice = ""
        if self.overlay is not None:
            self.overlay.close()
            self.overlay = None
        preferences = _preferences(self.home)
        preferences["mode"] = mode
        _save_preferences(self.home, preferences)
        self._open(mode)

    def _toggle_map_layer(self):
        overlay = self.overlay
        if overlay is None or overlay.painter is None or overlay.failure is not None:
            return
        overlay.set_enabled(not overlay.enabled)
        preferences = _preferences(self.home)
        preferences["map_layer"] = overlay.enabled
        _save_preferences(self.home, preferences)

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
                item = self.actions.pop(0)
                action, payload = item if type(item) is tuple else (item, None)
                recorder = self.recorder
                if action.startswith("share_"):
                    self._share_action(action, payload)
                elif action == "start" and recorder is not None:
                    recorder.start()
                elif action == "stop" and recorder is not None:
                    recorder.stop()
                elif action in ("simulation", "live"):
                    self._switch(action)
                elif action == "legacy":
                    self._toggle_legacy()
                elif action == "coverage":
                    self._start_coverage()
                elif action == "map_layer":
                    self._toggle_map_layer()
            self._poll_coverage()
            if self.overlay is not None:
                self.overlay.tick(self.recorder)
            self._tick_share()
        except Exception:
            self.actions.clear()
            if self.recorder is not None:
                self.recorder._notice("Action interrupted. Check the disk and the source.", True)
        self.snapshot = self._state()

    # Sharing (ADR 0006) -----------------------------------------------------

    def _share_action(self, action, payload):
        share = self.share
        if share is None:
            return
        if action == "share_check" and type(payload) is str:
            share.check(payload)
        elif action == "share_cancel":
            share.cancel()
        elif action == "share_agree":
            share.agree()
        elif action == "share_renew":
            share.renew()
        elif action == "share_pause":
            share.pause()
        elif action == "share_resume":
            share.resume()
        elif action == "share_withdraw":
            share.withdraw()

    def _tick_share(self):
        if self.share is None:
            return
        saved = self.recorder.last_saved if self.recorder is not None else None
        if saved is not self._saved_seen:
            self._saved_seen = saved
            self.share.kick()
        try:
            self.share.tick()
        except Exception:
            self.share.error = "unreachable"

    # Coverage map ------------------------------------------------------------

    def _sessions_root(self):
        if self.recorder is not None:
            return self.recorder.root
        return self.home / "sessions" / "py4gw-reforged"

    def _start_coverage(self):
        """Build the offline coverage page on a worker thread, then open it."""
        if self._coverage_job is not None:
            self.notice = _MESSAGES["coverage_busy"]
            return
        from . import world_context
        from .world_coverage import build_local_map
        variants = world_context.load(self.home)
        context_of = world_context.context_of(variants) if variants is not None else None
        root, out = self._sessions_root(), self.home / COVERAGE_FOLDER
        if self._coverage_pool is None:
            self._coverage_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="GWWB-coverage")
        self._coverage_job = self._coverage_pool.submit(build_local_map, root, out, context_of=context_of)
        self.notice = _MESSAGES["coverage_start"]

    def _poll_coverage(self):
        job = self._coverage_job
        if job is None or not job.done():
            return
        self._coverage_job = None
        try:
            result = job.result()
        except Exception:
            self.notice = _MESSAGES["coverage_failed"]
            return
        if result.get("state") != "ok":
            self.notice = _MESSAGES["coverage_empty"]
            return
        sessions, scopes, skipped = result.get("sessions", 0), result.get("scopes", 0), result.get("skipped", 0)
        detail = f"{sessions} recordings, {scopes} map areas" + (f", {skipped} unreadable set aside" if skipped else "")
        try:
            self.opener(result["html"])
        except Exception:
            self.notice = _MESSAGES["coverage_saved"] + f" ({detail})."
            return
        self.notice = f"Coverage map opened in your browser: {detail}."

    def _state(self):
        state = self.recorder.state() if self.recorder is not None else dict(
            source="unavailable", recording=False, saving=False, message="", error=True)
        if self.notice:
            state["message"] = (state.get("message") + " " if state.get("message") else "") + self.notice
        state.update(legacy_open=self.legacy is not None, live_available=self.live_available)
        source = getattr(self.recorder, "source", None)
        missing = getattr(source, "host_missing", None)
        if type(missing) is list:
            state["host_missing"] = list(missing)
        if self.overlay is not None:
            state.update(self.overlay.state())
        if self.build is not None:
            state.update(self.build.state())
        if self.share is not None:
            state.update(self.share.state())
        return state

    def draw(self, ui):
        ui.set_next_window_size(320, 300, 4)  # ImGuiCond_FirstUseEver
        action = self.view.draw(ui, self.snapshot)
        if action and len(self.actions) < 4:
            self.actions.append(action if type(action) is tuple else (action, None))
        if self.legacy is not None:
            self.legacy.draw(ui)
        if self.overlay is not None:
            self.overlay.draw()

    def close(self):
        """Close everything. Raises, keeping what failed, when a save cannot finish."""
        if self.legacy is not None:
            self._close_legacy()
        if self._coverage_pool is not None:
            # Reading saved files only: an unfinished page is simply not opened.
            self._coverage_pool.shutdown(wait=False, cancel_futures=True)
            self._coverage_pool = self._coverage_job = None
        if self.overlay is not None:
            self.overlay.close()
            self.overlay = None
        if self.share is not None:
            self.share.close()
            self.share = None
        if self.recorder is not None:
            self.recorder.close()
