"""SYN-PROJECTION-01. Invented raster controls, no assets or host."""

import json
import math
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"))
from gwwb_world.map_layers import PlanarView, check_landmarks, layers, portal_witnesses


def controls(map_id, plane):
    return [(map_id, plane, (-40, 100), (0, 0)),
            (map_id, plane, (160, 100), (1, 0)),
            (map_id, plane, (60, 50), (.5, .5)),
            (map_id, plane, (-40, 0), (0, 1))]


def bindings(root):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    pixel = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">II5B", 2, 1, 8, 2, 0, 0, 0))
             + chunk(b"IDAT", zlib.compress(b"\x00\x10\x20\x30\x40\x50\x60")) + chunk(b"IEND", b""))
    (root / "map_texture_0x5B.png").write_bytes(pixel)
    entries = [dict(map_id=m, filehash=91, png=True, terrain=False, bounds=[-40+dx, 0, 160+dx, 100])
               for m, dx in ((12, 0), (13, 250))]
    (root / "index.json").write_text(json.dumps(dict(version=1, maps=entries)), encoding="utf-8")
    return layers(root, {12, 13, 14})


class ProjectionTests(unittest.TestCase):
    def test_portal_candidate_is_neither_a_crossing_nor_a_destination(self):
        def visit(map_id, plane):
            samples = [dict(t_ms=i*500, observations=[dict(local_id=1, plane=plane, x=x, y=4)])
                       for i, x in enumerate((5, 3))]
            return dict(map_id=map_id, context=1, samples=samples)

        visits = [visit(12, None), visit(12, 1), visit(12, 2), visit(13, 1)]
        result = portal_witnesses(visits, 12, 1, (0, 0), radius=5)
        self.assertEqual(result["evidence"], [dict(visit=1, sample=1, t_ms=500,
                                                   local_id=1, context=1, distance=5)])
        self.assertIsNone(result["crossing"])
        self.assertIsNone(result["destination"])

    def test_planar_rotation_orientation_zoom_and_pan(self):
        view = PlanarView((60, 50), (100, 50), .5, zoom=4, angle=math.pi/2, pan=(7, -5))
        for control, pixel in zip(controls(12, 0), [(7, 245), (7, -155), (107, 45), (207, 245)], strict=True):
            self.assertLess(math.dist(view.project(control[2]), pixel), 1e-9)
            self.assertLess(math.dist(view.unproject(pixel), control[2]), 1e-9)
        for angle in (0, -.42, math.pi, 2.5):
            for zoom in (.15, 1., 15.):
                view = PlanarView((75, -20), (480, 360), 1.25, angle=angle, zoom=zoom, pan=(-170, 23))
                for _, _, xy, _ in controls(12, 0):
                    self.assertLess(math.dist(xy, view.unproject(view.project(xy))), 1e-9)

    def test_same_pixels_different_registration_unknown_layer(self):
        with tempfile.TemporaryDirectory() as temp:
            maps = bindings(Path(temp))
        native = check_landmarks(maps, 12, 1, controls(12, 1), tolerance=.25)
        shifted = check_landmarks(maps, 13, 1, controls(13, 1), tolerance=.25)
        self.assertEqual(native["png_sha256"], shifted["png_sha256"])
        self.assertEqual((native["status"], native["max_error"]), ("within_tolerance", 0))
        self.assertEqual((shifted["status"], shifted["max_error"]), ("offset", 250))
        absent = check_landmarks(maps, 14, 1, controls(14, 1), tolerance=.25)
        self.assertEqual((absent["status"], absent["max_error"]), ("unavailable", None))
        second = check_landmarks(maps, 12, 2, controls(12, 2), tolerance=.25)
        self.assertNotEqual(native["plane"], second["plane"])

    def test_reject_ambiguous_insufficient_or_invalid_landmarks(self):
        with tempfile.TemporaryDirectory() as temp:
            maps = bindings(Path(temp))
        valid = controls(12, 1)
        for invalid in (valid[:2], [valid[1], *valid], [*valid, controls(13, 1)[0]],
                        [*valid, controls(12, 2)[0]], [*valid, (12, 1, (0, math.nan), (.1, .2))],
                        [*valid, (12, 1, (0, 0), (1.01, .5))],
                        [(12, 1, (i, i), (i/3, i/3)) for i in range(3)]):
            with self.assertRaises(ValueError):
                check_landmarks(maps, 12, 1, invalid, tolerance=.25)
        for value in (0, -1, True, float("inf"), None):
            with self.assertRaises(ValueError):
                PlanarView((0, 0), (50, 50), value)
