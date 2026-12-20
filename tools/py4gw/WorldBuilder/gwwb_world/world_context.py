"""Seasonal and event context of a map, read from the host's own variant table.

Guild Wars serves some outposts under a separate map id during a festival,
for example a Wintersday Kamadan beside the regular one. Py4GW Reforged keeps a
table from each such variant to its regular map. This module copies that table,
as read at run time, into a private local file so that offline tools can keep
festival observations apart from the regular population of the same place.

Nothing here is a calendar guess. A map is classified from the host table only:

- ``event``: a listed variant. ``event`` names the festival when the host map
  name says it, else None (unnamed event).
- ``regular``: the regular map of a listed variant (basis ``host_map_variant``)
  or a map the table never lists (basis ``no_known_variant``: the table may be
  incomplete, so this is weaker).
- ``unknown``: no map id, or no table on this computer yet.
"""
import json
import os
from pathlib import Path
import tempfile

FORMAT = "gwwb-map-variants"
VERSION = 1
FILE = Path("host") / "map-variants.json"
MAX_BYTES = 256 * 1024
MAX_VARIANTS = 4096
_LABEL_MAX = 64


def _uint(value):
    return type(value) is int and 0 < value < 2 ** 31


def event_label(variant_name, base_name):
    """Festival label from host map names, e.g. "Wintersday", or None.

    The text after the regular map's name, else a trailing " - Label" or
    "(Label)" when the two names are spelled differently.
    """
    if type(variant_name) is not str:
        return None
    if type(base_name) is str and base_name and variant_name.startswith(base_name):
        rest = variant_name[len(base_name):]
    elif " - " in variant_name:
        rest = variant_name.rsplit(" - ", 1)[1]
    elif variant_name.endswith(")") and "(" in variant_name:
        rest = variant_name.rsplit("(", 1)[1]
    else:
        return None
    rest = rest.strip(" -()\t")
    if 0 < len(rest) <= _LABEL_MAX and rest.isprintable():
        return rest
    return None


def from_host(table, map_name):
    """Build a document from the host table {variant: base} and a name lookup.

    Entries with invalid ids are left out. Raises ValueError when nothing is usable.
    """
    if type(table) is not dict:
        raise ValueError("No variant table")
    variants = []
    for variant, base in table.items():
        if not (_uint(variant) and _uint(base)) or variant == base:
            continue
        try:
            label = event_label(map_name(variant), map_name(base))
        except Exception:
            label = None
        variants.append(dict(map_id=variant, base_map_id=base, event=label))
    if not variants or len(variants) > MAX_VARIANTS:
        raise ValueError("No variant table")
    variants.sort(key=lambda item: item["map_id"])
    return dict(format=FORMAT, version=VERSION, source="py4gw-reforged", variants=variants)


def validate(document):
    """Return the document if it is a valid map-variants v1, else raise ValueError."""
    if (type(document) is not dict or set(document) != {"format", "version", "source", "variants"}
            or document["format"] != FORMAT or document["version"] != VERSION
            or document["source"] != "py4gw-reforged" or type(document["variants"]) is not list
            or not 0 < len(document["variants"]) <= MAX_VARIANTS):
        raise ValueError("Invalid map variants")
    seen = set()
    for item in document["variants"]:
        if (type(item) is not dict or set(item) != {"map_id", "base_map_id", "event"}
                or not _uint(item["map_id"]) or not _uint(item["base_map_id"])
                or item["map_id"] == item["base_map_id"] or item["map_id"] in seen
                or not (item["event"] is None or (type(item["event"]) is str and 0 < len(item["event"]) <= _LABEL_MAX
                                                  and item["event"].isprintable()))):
            raise ValueError("Invalid map variants")
        seen.add(item["map_id"])
    return document


def encode(document):
    return json.dumps(validate(document), sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def load(home):
    """The local table, or None when absent or unreadable (never a guess)."""
    path = Path(home) / FILE
    try:
        with open(path, "rb") as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return None
        return validate(json.loads(data.decode("ascii")))
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def save(home, document):
    """Write the table if it changed. Returns True when the file now matches."""
    data = encode(document)
    path = Path(home) / FILE
    try:
        with open(path, "rb") as stream:
            if stream.read(MAX_BYTES + 1) == data:
                return True
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=path.parent, suffix=".part")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)
    return True


def classify(map_id, document):
    """Context of one map id. Never raises; unknown when it cannot be told."""
    if not _uint(map_id) or document is None:
        return dict(kind="unknown", event=None, base_map_id=None, basis="no_table" if _uint(map_id) else "no_map")
    bases = set()
    for item in document["variants"]:
        if item["map_id"] == map_id:
            return dict(kind="event", event=item["event"], base_map_id=item["base_map_id"],
                        basis="host_map_variant")
        bases.add(item["base_map_id"])
    if map_id in bases:
        return dict(kind="regular", event=None, base_map_id=map_id, basis="host_map_variant")
    return dict(kind="regular", event=None, base_map_id=map_id, basis="no_known_variant")


def context_of(document):
    """A callable map_id -> context dict, for offline tools."""
    return lambda map_id: classify(map_id, document)


def refresh_from_host(home, map_name):
    """Inside Py4GW only: copy the host table to the local file. Never raises."""
    try:
        import importlib
        enums = importlib.import_module("Py4GWCoreLib.enums_src.Map_enums")
        return save(home, from_host(getattr(enums, "map_variants_to_base", None), map_name))
    except Exception:
        return False
