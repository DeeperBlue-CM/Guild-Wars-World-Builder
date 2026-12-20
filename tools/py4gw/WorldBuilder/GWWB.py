"""Reforged widget entry point. Importing it does not start a recording."""

import importlib.util
import os
from pathlib import Path
import sys

MODULE_NAME = "GWWB | World Recorder"
MODULE_CATEGORY = "Tools"
MODULE_TAGS = ["GWWB", "Maps", "Recorder"]
OPTIONAL = True

_PACKAGE = "_gwwb_world"
# One live app per game process, whatever copy of this file the host loaded.
# The host can load this file again under a new module name (widget reload,
# discovery) while an older copy still exists. The registry lets the new copy
# close an idle old app, or adopt one that is recording, instead of finding the
# recordings folder locked and reporting that a recording is already running.
_REGISTRY = "_gwwb_registry"
_TOKEN = object()  # This copy of the file, even when reloaded under the same name.
_app = None
_failed = False
_disabled = False


def _registry():
    registry = sys.modules.get(_REGISTRY)
    if registry is None:
        registry = type(sys)(_REGISTRY)
        registry.app = registry.owner = None
        sys.modules[_REGISTRY] = registry
    return registry


def _busy(app):
    recorder = getattr(app, "recorder", None)
    return recorder is not None and (recorder.recording or recorder.saving is not None)


def _load():
    # The host loads individual scripts by filename, not as package members.
    # It can keep child modules cached across toggles: drop them so an updated
    # widget never mixes old and new code. Only done while no app is open.
    for name in [key for key in sys.modules if key == _PACKAGE or key.startswith(_PACKAGE + ".")]:
        del sys.modules[name]
    folder = Path(__file__).resolve().parent / "gwwb_world"
    spec = importlib.util.spec_from_file_location(_PACKAGE, folder / "__init__.py",
                                                  submodule_search_locations=[str(folder)])
    package = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = package
    spec.loader.exec_module(package)
    return package.create_app(Path(os.environ["LOCALAPPDATA"]) / "GWWB")


def on_enable():
    global _app, _failed, _disabled
    _disabled = False
    if _app is not None:
        return
    registry = _registry()
    previous = registry.app
    try:
        if previous is not None:
            if _busy(previous):
                # Keep the recording running: this copy shows and drives it.
                _app, _failed = previous, False
                registry.owner = _TOKEN
                return
            previous.close()
            registry.app = None
        _app = _load()
        registry.app, registry.owner = _app, _TOKEN
        _failed = False
    except Exception:
        # Host logs can be shared. Never print paths, user settings or upstream data.
        _failed = True


def _superseded():
    """A newer copy took over this app: stop driving it, silently."""
    global _app, _disabled
    if _app is not None and _registry().owner is not _TOKEN:
        _app, _disabled = None, True
    return _disabled and _app is None


def update():
    # Only start on our own after a host that never calls on_enable, never
    # after on_disable: a late update from a disabled copy must not reopen.
    if _superseded():
        return
    if _app is None and not _failed and not _disabled:
        on_enable()
    if _app is not None:
        _app.update()


def draw():
    import PyImGui as ui
    if _superseded():
        return
    if _app is not None:
        _app.draw(ui)
    elif _failed and not _disabled:
        visible = ui.begin(MODULE_NAME)
        try:
            if visible:
                ui.text_wrapped("GWWB could not start. Close any other GWWB window, then check the disk and Py4GW.")
                if ui.button("Retry##reload"):
                    on_enable()
        finally:
            ui.end()


def on_disable():
    global _app, _failed, _disabled
    _disabled = True
    if _app is not None:
        try:
            _app.close()
        except Exception:
            # Keep the app and its locks for a retry on re-enable.
            return
        registry = _registry()
        if registry.app is _app:
            registry.app = registry.owner = None
        _app = None
    _failed = False
