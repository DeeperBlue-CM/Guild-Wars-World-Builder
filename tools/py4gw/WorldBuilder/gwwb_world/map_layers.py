"""Local GWMB exports only. No asset lookup by game ID or access to the game."""
import base64
import hashlib
import json
import math
from pathlib import Path
import struct
import zlib

from .board import _check_path, _read, _unique_keys
from .gwmb import load_map


def _number(value):
    return type(value) in (float, int) and abs(value) < 2**53


def _point(xy):
    if type(xy) not in (tuple, list) or len(xy) != 2 or not all(map(_number, xy)):
        raise ValueError("Invalid point")
    return tuple(xy)


class PlanarView:
    """Orthographic XY control fixture, including rotated compass views.

    The world centre maps to the screen centre plus pan, with Y pointing up
    in the world and down on screen. Angles are in radians. A 3D perspective
    or an inclined view cannot be inverted with only two coordinates.
    """

    def __init__(self, world_center, screen_center, pixels_per_unit, *, zoom=1, angle=0, pan=(0, 0)):
        self.x, self.y = _point(world_center)
        cx, cy = _point(screen_center)
        dx, dy = _point(pan)
        self.cx, self.cy = _point((cx + dx, cy + dy))
        scale, zoom = _point((pixels_per_unit, zoom))
        if not _number(angle) or scale <= 0 or zoom <= 0 or scale * zoom == 0:
            raise ValueError("Invalid projection scale")
        self.scale = scale * zoom
        self.cos, self.sin = math.cos(angle), math.sin(angle)

    def project(self, world):
        x, y = _point(world)
        u, v = x - self.x, y - self.y
        return _point((self.cx + (u * self.cos - v * self.sin) * self.scale,
                       self.cy - (u * self.sin + v * self.cos) * self.scale))

    def unproject(self, screen):
        x, y = _point(screen)
        a, b = (x - self.cx) / self.scale, (self.cy - y) / self.scale
        return _point((self.x + a * self.cos + b * self.sin,
                       self.y - a * self.sin + b * self.cos))


def check_landmarks(meshes, map_id, plane, controls, *, tolerance):
    """Check independent XY / normalized raster pairs on ONE variant and plane.

    Each control is (map_id, plane, (world_x, world_y), (image_u, image_v)).
    Pixel edges map to [0,1] from top left. Residuals are in source XY units.
    """
    if (type(map_id) is not int or not 1 <= map_id < 2**31 or type(plane) is not int
            or not 0 <= plane < 2**64 or type(tolerance) not in (float, int)
            or not 0 <= tolerance < 2**53):
        raise ValueError("Invalid calibration context")
    mesh = meshes.get(str(map_id))
    if mesh is None or not mesh.get("png_sha256"):
        return dict(map_id=map_id, plane=plane, status="unavailable", max_error=None,
                    tolerance=tolerance, residuals=[])
    left, bottom, right, top = _bounds(mesh["raster_bounds"])
    residuals, worlds, images = [], [], []
    for variant, level, point, image in controls:
        if type(variant) is not int or type(level) is not int or variant != map_id or level != plane:
            raise ValueError("Mixed controls")
        x, y = _point(point)
        u, v = _point(image)
        if not (0 <= u <= 1 and 0 <= v <= 1):
            raise ValueError("Image control outside raster")
        worlds.append((x, y))
        images.append((u, v))
        residuals.append(math.hypot(left + u * (right - left) - x, top - v * (top - bottom) - y))

    for points in (worlds, images):
        if len(set(points)) != len(points) or len(points) < 3:
            raise ValueError("Need three distinct landmarks")
        (x, y), (a, b) = points[:2]
        if all((a - x) * (d - y) == (b - y) * (c - x) for c, d in points[2:]):
            raise ValueError("Collinear landmarks")
    worst = max(residuals)
    return dict(map_id=map_id, plane=plane, status="within_tolerance" if worst <= tolerance else "offset",
                max_error=worst, tolerance=tolerance, residuals=residuals,
                png_sha256=mesh["png_sha256"], raster_bounds=list(mesh["raster_bounds"]))


def portal_witnesses(visits, map_id, plane, landmark, *, radius):
    """Nearest observation per validated visit near a candidate portal.

    The location of an entity cannot confirm crossing or destination.
    """
    if (type(map_id) is not int or not 1 <= map_id < 2**31 or type(plane) is not int
            or not 0 <= plane < 2**64 or not _number(radius) or radius < 0):
        raise ValueError("Invalid portal context")
    xy = _point(landmark)
    evidence = []
    for index, visit in enumerate(visits):
        if visit["map_id"] != map_id:
            continue
        closest = None
        for sample_index, sample in enumerate(visit["samples"]):
            for obs in sample["observations"]:
                if obs["plane"] != plane:
                    continue
                distance = math.dist(xy, _point((obs["x"], obs["y"])))
                if distance <= radius and (closest is None or distance < closest["distance"]):
                    closest = dict(visit=index, sample=sample_index, t_ms=sample["t_ms"],
                                   local_id=obs["local_id"], context=visit["context"], distance=distance)
        if closest is not None:
            evidence.append(closest)
    return dict(map_id=map_id, plane=plane, landmark=xy, radius=radius,
                evidence=evidence, crossing=None, destination=None)


def _png(data):
    # Only retain the static image. No text chunks, profiles, or other metadata.
    if not data or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid map image")
    out = bytearray(data[:8])
    offset, pixels = 8, False
    while offset + 12 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + size + 12
        if end > len(data) or zlib.crc32(data[offset+4:end-4]) != int.from_bytes(data[end-4:end], "big"):
            raise ValueError("Damaged map image")
        if offset == 8:
            if kind != b"IHDR" or size != 13:
                raise ValueError("Missing header")
            w, h = struct.unpack_from(">II", data, offset + 8)
            if not (0 < w <= 16384 and 0 < h <= 16384):
                raise ValueError("Invalid image dimensions")
        elif kind == b"IHDR":
            raise ValueError("Duplicate header")
        if kind == b"IDAT" and size:
            pixels = True
        if kind in (b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"):
            out.extend(data[offset:end])
        if kind == b"IEND":
            if size or not pixels or end != len(data):
                raise ValueError("Incomplete map image")
            return "data:image/png;base64," + base64.b64encode(out).decode("ascii")
        offset = end
    raise ValueError("Missing end of image")


def _bounds(rect):
    if (type(rect) is not list or len(rect) != 4
            or not all(type(v) in (int, float) and math.isfinite(v) and abs(v) < 2**53 for v in rect)
            or rect[0] >= rect[2] or rect[1] >= rect[3]):
        raise ValueError("Invalid map bounds")
    return rect


def layers(directory, map_ids):
    if directory is None:
        return {}
    root = Path(directory)
    if not _check_path(root, directory=True):
        raise ValueError("Missing local map directory")
    raw = _read(root / "index.json", 1024 * 1024)
    if not raw:
        raise ValueError("Missing map index")
    index = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_keys)
    if (type(index) is not dict or set(index) != {"version", "maps"}
            or type(index["version"]) is not int or index["version"] != 1
            or type(index["maps"]) is not list):
        raise ValueError("Invalid map index")
    seen, result = set(), {}
    for entry in index["maps"]:
        if (type(entry) is not dict or not {"map_id", "filehash"} <= entry.keys()
                or entry.keys() - {"map_id", "filehash", "png", "terrain", "bounds", "z_sign"}):
            raise ValueError("Unknown map fields")
        key, filehash = entry["map_id"], entry["filehash"]
        png, terrain = entry.get("png", False), entry.get("terrain", True)
        sign = entry.get("z_sign", 1)
        if (type(key) is not int or not 1 <= key < 2**31 or key in seen
                or type(filehash) is not int or not 1 <= filehash < 2**32
                or type(sign) is not int or sign not in (-1, 1)
                or type(png) is not bool or type(terrain) is not bool or not (png or terrain)
                or ("bounds" in entry and not png) or (not terrain and "bounds" not in entry)):
            raise ValueError("Invalid map binding")
        seen.add(key)
        if key not in map_ids:
            continue
        mesh = load_map(root, filehash) if terrain else dict(
            filehash=filehash, vertices=[], faces=[], bounds=_bounds(entry["bounds"]))
        if png:
            data = _read(root / f"map_texture_0x{filehash:X}.png", 128 * 1024 * 1024)
            mesh["raster_bounds"] = _bounds(entry.get("bounds", mesh.get("raster_bounds")))
            mesh["png"] = _png(data)
            mesh["png_sha256"] = hashlib.sha256(data).hexdigest()
        # Version the source frame independently of view scale, pan and screen size.
        # The browser binds these conventions to the actual bounds, sign and file hashes.
        mesh["calibration"] = dict(
            version=1, origin=[0, 0], terrain_axes=["x", "z", "y"] if terrain else None,
            raster_origin="top-left" if png else None,
            raster_bounds_source=("manifest" if "bounds" in entry else "gwmb-orthographic") if png else None,
        )
        mesh["z_sign"] = sign
        result[str(key)] = mesh
    return result
