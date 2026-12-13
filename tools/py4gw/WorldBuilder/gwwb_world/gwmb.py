"""Read only the terrain of a supplied GuildWarsMapBrowser map JSON export."""

from hashlib import sha256
import json
import math
from pathlib import Path

from .board import _read

MAX_BYTES = 512 * 1024 * 1024
MAX_VERTICES = 2_000_000
MAX_FACES = 4_000_000
_FIELDS = frozenset("filehash min_x min_z max_x max_z terrain width height vertices indices pos x y z".split())


def _object(pairs):
    # Discard unrelated properties while decoding. Never follow referenced files.
    seen = set()
    result = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError("Duplicate JSON key")
        seen.add(key)
        if key in _FIELDS:
            result[key] = value
    return result


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite number")
    return number


def _coordinate(n):
    # Keep the exported numbers. Do not silently round integers on the way to JS.
    if (type(n) not in (int, float) or (type(n) is int and abs(n) > 2**53 - 1)
            or abs(n) > 3.4028234663852886e38):
        raise ValueError("Invalid coordinate")
    return n


def _integer(n, minimum, maximum):
    if type(n) is not int or not minimum <= n <= maximum:
        raise ValueError("Invalid integer")
    return n


def _collinear(a, b, c):
    # Check all three projections. A vertical face can have zero plan area.
    u, v, w = (b[i] - a[i] for i in range(3))
    x, y, z = (c[i] - a[i] for i in range(3))
    return u * y == v * x and v * z == w * y and w * x == u * z


def _mesh(rows, indices):
    if type(rows) is not list or not 3 <= len(rows) <= MAX_VERTICES:
        raise ValueError("Invalid vertex array")
    if type(indices) is not list or not 3 <= len(indices) <= MAX_FACES * 3 or len(indices) % 3:
        raise ValueError("Invalid triangle array")

    vertices, positions, remap = [], {}, []
    for row in rows:
        pos = row["pos"]
        xyz = tuple(_coordinate(pos[key]) for key in ("x", "z", "y"))
        if xyz not in positions:
            positions[xyz] = len(vertices)
            vertices.append([*xyz, None])  # No navigation plane supplied by this mesh.
        remap.append(positions[xyz])
    del positions

    faces, seen = [], set()
    count = len(vertices)
    for i in range(0, len(indices), 3):
        face = [remap[_integer(index, 0, len(rows) - 1)] for index in indices[i:i + 3]]
        a, b, c = sorted(face)
        key = (a * count + b) * count + c
        if key in seen or a == b or b == c or _collinear(vertices[a], vertices[b], vertices[c]):
            raise ValueError("Duplicate or degenerate triangle")
        seen.add(key)
        faces.append(face)
    return vertices, faces


def load_map(directory: Path, filehash: int) -> dict:
    """Return original mesh coordinates and the orthographic raster bounds."""
    try:
        _integer(filehash, 1, 2**32 - 1)
        path = Path(directory) / f"map_{filehash}.json"
        # Bound the buffered read to the actual file, even for tiny test maps.
        size = _integer(path.lstat().st_size, 1, MAX_BYTES)
        raw = _read(path, size)
        if not raw or len(raw) != size:
            raise ValueError("Missing map")
        digest = sha256(raw).hexdigest()
        document = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_object,
                              parse_constant=_finite, parse_float=_finite)
        del raw
        _integer(document["filehash"], filehash, filehash)
        bounds = [_coordinate(document[key]) for key in ("min_x", "min_z", "max_x", "max_z")]
        x, z, max_x, max_z = bounds
        terrain = document["terrain"]
        width = _integer(terrain["width"], 2, 2**32 - 1)
        height = _integer(terrain["height"], 2, 2**32 - 1)
        raster = [x + 24, z - 24, x + (width - 1) * 96 - 24, z + (height - 1) * 96 - 72]
        if x >= max_x or z >= max_z or raster[0] >= raster[2] or raster[1] >= raster[3]:
            raise ValueError("Invalid bounds")
        vertices, faces = _mesh(terrain["vertices"], terrain["indices"])
        return dict(vertices=vertices, faces=faces, filehash=filehash, sha256=digest,
                    bounds=bounds, raster_bounds=raster)
    except (OSError, KeyError, TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError("Missing or invalid GuildWarsMapBrowser terrain export") from None
