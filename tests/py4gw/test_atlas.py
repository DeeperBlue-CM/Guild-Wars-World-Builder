"""SYN-ATLAS-01. Verified offline links, private labels and local maps."""
import base64
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "py4gw"))
from atlas_demo import create_demo
from WorldBuilder.gwwb_world.atlas import build_board, render
from WorldBuilder.gwwb_world.map_layers import layers
from WorldBuilder.gwwb_world.visit import encode_visit


def sample_png():
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag+data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B",2,1,8,2,0,0,0))
            + chunk(b"tEXt",b"Author\0SECRET") + chunk(b"IDAT", zlib.compress(b"\0\xff\0\0\0\xff\0"))
            + chunk(b"IEND", b""))


class AtlasTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "Atlas.html"

    def test_published_demo_can_be_rebuilt_from_disk(self):
        data = create_demo(self.root)
        html = self.output.read_bytes()
        self.assertEqual(len(data["meshes"]["12"]["faces"]), 12288)
        self.assertNotIn("13", data["meshes"])
        self.assertEqual(len(data["missing"]), 1)
        self.assertEqual(len(data["visits"]), 7)
        self.assertEqual(data["analysis"]["patrols"][0]["loops"], 2)
        self.assertEqual(data["analysis"]["dialogues"][0]["unassigned"][0]["following"]["sample"],3)
        self.assertEqual(data["export"]["package"].encode(), (self.root/"12"/"agents.json").read_bytes())
        build_board(self.root,"synthetic",self.output,maps=self.root/"maps",
                    review=json.loads((self.root/"review.json").read_bytes()))
        self.assertEqual(self.output.read_bytes(),html)
        (self.root/"synthetic"/"12-npc-1-1.json").write_bytes(b"SECRET")
        with self.assertRaises(ValueError):
            build_board(self.root,"synthetic",self.output)
        self.assertEqual(self.output.read_bytes(),html)
        self.assertFalse(list(self.root.glob("*.part")))

    def test_png_only_calibration_and_metadata(self):
        row = dict(map_id=7,filehash=91,terrain=False,png=True,bounds=[-80,-50,60,30])
        (self.root/"index.json").write_text(json.dumps(dict(version=1,maps=[row])))
        (self.root/"map_texture_0x5B.png").write_bytes(sample_png())
        layer = layers(self.root,{7})["7"]
        self.assertEqual(layer["raster_bounds"],row["bounds"])
        self.assertEqual(layer["png_sha256"],hashlib.sha256(sample_png()).hexdigest())
        self.assertNotIn(b"SECRET", base64.b64decode(layer["png"].split(",")[1]))
        self.assertEqual(layers(self.root,{8}),{})
        (self.root/"map_texture_0x5B.png").write_bytes(sample_png()[:-1])
        with self.assertRaises(ValueError):
            layers(self.root,{7})
        for rows in ([row,row],[dict(row,bounds=[0,0,-1,1])],[dict(row,path="SECRET")],
                     [dict(row,filehash=True)],[dict(row,terrain=False,png=False)]):
            (self.root/"index.json").write_text(json.dumps(dict(version=1,maps=rows)))
            with self.assertRaises(ValueError):
                layers(self.root,{7})

    def test_empty_plan_and_missing_maps(self):
        (self.root/"plan.json").write_text('{"version":1,"jobs":[]}')
        empty = build_board(self.root,"synthetic",self.output)
        self.assertEqual(empty["planned"],0)
        self.assertIsNone(empty["export"])
        with self.assertRaises(ValueError):
            build_board(self.root,"synthetic",self.output,maps=self.root)
        with self.assertRaises(ValueError):
            build_board(self.root,"py4gw-reforged",self.output,review={})

    def test_catalogue_display_escapes_text_and_preserves_input(self):
        source = "py4gw-reforged"
        (self.root/"plan.json").write_text('{"version":1,"jobs":[{"map_id":7,"category":"dialogue","context":1,"slot":1}]}')
        point = dict(local_id=2**63, model_id=4, x=10,y=20,z=None,plane=0,dialogue_ref=9)
        frame = dict(t_ms=1, observations=[point], quests=None,dialogue=dict(id=9,text=None,choices=[],selected=None))
        job = (7,"dialogue",1,1)
        raw = encode_visit(job, source,1,[frame])
        folder = self.root/source
        folder.mkdir()
        path = folder / "7-dialogue-1-1.json"
        path.write_bytes(raw)
        (folder/"ignore.json").write_bytes(b"SECRET")
        catalog = [dict(id=9,text="</script><script>window.injected=true</script>",choices=[])]
        result = build_board(self.root,source,self.output,catalog)
        html = self.output.read_bytes()
        self.assertEqual(render(result),html)
        self.assertNotIn(b"<script>window.injected",html)
        self.assertNotIn(b"SECRET",html)
        self.assertIn(b'"9223372036854775808"',html)
        self.assertEqual(path.read_bytes(),raw)
        point["x"] = 1e100
        path.write_bytes(encode_visit(job,source,1,[frame]))
        with self.assertRaises(ValueError):
            build_board(self.root,source,self.output)
        self.assertEqual(self.output.read_bytes(),html)
