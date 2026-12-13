"""Reforged widget entry point. Importing it does not start a visit."""

import importlib.util
import os
from pathlib import Path
import sys

MODULE_NAME = "GWWB | Carnet de visites"
MODULE_CATEGORY = "Tools"
MODULE_TAGS = ["GWWB", "Maps"]
OPTIONAL = True

_app = None
_failed = False


def _load():
    # The host loads individual scripts by filename, not as package members.
    folder = Path(__file__).resolve().parent / "gwwb_world"
    spec = importlib.util.spec_from_file_location("_gwwb_world", folder / "__init__.py",
                                                  submodule_search_locations=[str(folder)])
    package = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = package
    spec.loader.exec_module(package)
    return package.create(Path(os.environ["LOCALAPPDATA"]) / "GWWB")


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
                ui.text_wrapped("Démarrage impossible. Fermez toute autre instance du carnet et vérifiez le disque, la configuration et Py4GW.")
                if ui.button("Réessayer##reload"):
                    on_enable()
        finally:
            ui.end()


def on_disable():
    global _app, _failed
    if _app is not None:
        try:
            _app.controller.close()
        except Exception:
            # Keep the controller and its lock available for retry on re-enable.
            _app.actions.clear()
            _app.controller._notice("Sauvegarde locale impossible. Vérifiez le disque puis réessayez.", True)
            _app.snapshot = _app.controller.state()
            return
        _app = None
    _failed = False
