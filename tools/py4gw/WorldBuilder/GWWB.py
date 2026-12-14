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
_app = None
_failed = False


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
    global _app, _failed
    if _app is None:
        try:
            _app = _load()
            _failed = False
        except Exception:
            # Host logs can be shared. Never print paths, user settings or upstream data.
            _failed = True


def update():
    if _app is None and not _failed:
        on_enable()
    if _app is not None:
        _app.update()


def draw():
    import PyImGui as ui
    if _app is not None:
        _app.draw(ui)
    elif _failed:
        visible = ui.begin(MODULE_NAME)
        try:
            if visible:
                ui.text_wrapped("GWWB could not start. Close any other GWWB window, then check the disk and Py4GW.")
                if ui.button("Retry##reload"):
                    on_enable()
        finally:
            ui.end()


def on_disable():
    global _app, _failed
    if _app is not None:
        try:
            _app.close()
        except Exception:
            # Keep the app and its locks for a retry on re-enable.
            return
        _app = None
    _failed = False
