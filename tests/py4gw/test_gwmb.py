"""SYN-GWMB-01. Invented triangles only, independent of any upstream files."""

from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"))
from gwwb_world import gwmb
from gwwb_world.map_layers import layers


def fixture():
    points = [(-12, 0, 3.5), (10, 0, 3.5), (10, 7, 3.5), (-12, 0, 3.5), (-12, -1, 50)]
    return dict(filehash=91, min_x=-32, min_z=-16, max_x=250, max_z=168,
                terrain=dict(width=4, height=3,
                             vertices=[dict(pos=dict(x=x, y=y, z=z), uv="SECRET") for x, y, z in points],
                             indices=[2, 1, 0, 3, 1, 4], textures=["SECRET"]),
                models=["SECRET"], note="SECRET")


class MapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "map_91.json"

    def write(self, document):
        raw = json.dumps(document).encode()
        self.path.write_bytes(raw)
        return raw

    def reject(self, filehash=91):
        with self.assertRaises(ValueError) as caught:
            gwmb.load_map(self.root, filehash)
        self.assertNotIn("SECRET", str(caught.exception))
        self.assertNotIn(str(self.root), str(caught.exception))

    def test_axes_full_digest_bounds_and_vertical_triangle(self):
        raw = self.write(fixture())
        expected = dict(filehash=91, sha256=sha256(raw).hexdigest(),
                        bounds=[-32, -16, 250, 168], raster_bounds=[-8, -40, 232, 104],
                        vertices=[[-12, 3.5, 0, None], [10, 3.5, 0, None],
                                  [10, 3.5, 7, None], [-12, 50, -1, None]],
                        faces=[[2, 1, 0], [0, 1, 3]])
        with patch.object(gwmb, "_read", wraps=gwmb._read) as read:
            self.assertEqual(gwmb.load_map(self.root, 91), expected)
            read.assert_called_once_with(self.path, len(raw))
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(gwmb.load_map(self.root, 91), expected)

    def test_filename_and_document_must_match(self):
        self.reject()
        with patch.object(gwmb, "_read") as read:
            for value in (True, -1, 0, 91.0, 2**32, "../SECRET"):
                self.reject(value)
            read.assert_not_called()
        for value in (True, 92, 91.0, "91"):
            self.write(dict(fixture(), filehash=value))
            self.reject()

    def test_same_files_can_have_different_registrations(self):
        self.write(fixture())

        def chunk(tag, data):
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

        pixel = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">II5B", 1, 1, 8, 2, 0, 0, 0))
                 + chunk(b"IDAT", zlib.compress(b"\x00\x10\x20\x30")) + chunk(b"IEND", b""))
        (self.root / "map_texture_0x5B.png").write_bytes(pixel)

        def read(**kwargs):
            binding = dict(map_id=7, filehash=91, png=True, **kwargs)
            (self.root / "index.json").write_text(json.dumps(dict(version=1, maps=[binding])))
            return layers(self.root, {7})["7"]

        auto = read()
        self.assertEqual(auto["calibration"], dict(version=1, origin=[0, 0], terrain_axes=["x", "z", "y"],
                                                   raster_origin="top-left", raster_bounds_source="gwmb-orthographic"))
        manual = read(bounds=auto["raster_bounds"])
        self.assertEqual(manual["calibration"]["raster_bounds_source"], "manifest")
        shifted = read(bounds=[242, -40, 482, 104])
        self.assertNotEqual(manual["raster_bounds"], shifted["raster_bounds"])
        self.assertEqual(manual["bounds"], shifted["bounds"])
        for field in ("filehash", "sha256", "png_sha256"):
            self.assertEqual(manual[field], shifted[field])
        inverted = read(bounds=auto["raster_bounds"], z_sign=-1)
        self.assertEqual((manual["z_sign"], inverted["z_sign"]), (1, -1))
        raster_only = read(terrain=False, bounds=auto["raster_bounds"])
        self.assertIsNone(raster_only["calibration"]["terrain_axes"])

    def test_invalid_shapes_numbers_and_bounds(self):
        for changes in (dict(min_x=251), dict(max_z=-16), dict(min_z=False),
                        dict(min_x=float("nan")), dict(max_z=float("inf")), dict(terrain=None)):
            self.write(dict(fixture(), **changes))
            self.reject()
        for key, value in (("width", True), ("height", 1), ("width", 2**32),
                           ("vertices", [None] * 3), ("indices", [])):
            document = fixture()
            document["terrain"][key] = value
            self.write(document)
            self.reject()
        for value in ("SECRET", True, None, 2**53 + 1, float("inf")):
            document = fixture()
            document["terrain"]["vertices"][0]["pos"]["y"] = value
            self.write(document)
            self.reject()

    def test_indices_degeneracy_and_repeated_faces(self):
        for values in ([1, 2], [0, 1, -1], [1, 2, 5], [0, True, 2], [0, 1, 2.0],
                       [0, 0, 1], [0, 1, 3], [0, 1, 2, 2, 1, 3]):
            document = fixture()
            document["terrain"]["indices"] = values
            self.write(document)
            self.reject()
        document = fixture()
        document["terrain"]["vertices"][2]["pos"].update(x=20, y=0)
        self.write(document)
        self.reject()

    def test_ambiguous_documents_and_size_limits(self):
        raw = self.write(fixture())
        for key in (b'"filehash": 91', b'"x": -12'):
            self.path.write_bytes(raw.replace(key, key + b"," + key, 1))
            self.reject()
        for bad in (b"\xff", b"[]", b"{}", raw[:-1], raw + raw, raw.replace(b"3.5", b"1e500")):
            self.path.write_bytes(bad)
            self.reject()
        self.write(fixture())
        for key, value in (("MAX_BYTES", len(raw) - 1), ("MAX_VERTICES", 4), ("MAX_FACES", 1)):
            with patch.object(gwmb, key, value):
                self.reject()
