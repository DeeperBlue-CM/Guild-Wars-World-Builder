"""The only bridge from the dataset to the recorder code: the gwwb-session v1 reader.

The reader modules (world_store and what it imports) are loaded under a private
package name without executing gwwb_world/__init__.py. Neither the widget
lifecycle, the recorder, the synthetic world nor any host module is imported.
Nothing here needs a game or Py4GW.
"""
from hashlib import sha256
import importlib
import importlib.machinery
import importlib.util
from pathlib import Path
import sys

WORLD = Path(__file__).resolve().parents[2] / "py4gw" / "WorldBuilder" / "gwwb_world"
PACKAGE = "gwwb_session_reader"
READER_MODULES = ("world_store.py", "world_delta.py", "world_schema.py")


def _store():
    if PACKAGE not in sys.modules:
        spec = importlib.machinery.ModuleSpec(PACKAGE, None, is_package=True)
        spec.submodule_search_locations = [str(WORLD)]
        sys.modules[PACKAGE] = importlib.util.module_from_spec(spec)
    return importlib.import_module(PACKAGE + ".world_store")


def load_session(path, *, allow_partial=False):
    """Validated manifest record and decoded rows. Raises ValueError on any defect."""
    return _store().load_session(path, allow_partial=allow_partial)


def provenance():
    """Reader identity: format constants and digests of the reader sources (LF-normalized)."""
    store = _store()
    modules = {}
    for name in READER_MODULES:
        raw = (WORLD / name).read_bytes().replace(b"\r\n", b"\n")
        modules[name] = sha256(raw).hexdigest()
    return dict(format=store.FORMAT, version=store.VERSION, producer=store.PRODUCER, modules=modules)
