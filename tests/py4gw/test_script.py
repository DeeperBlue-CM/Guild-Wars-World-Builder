"""Synthetic-only tests of the host callback, publication and independent Rust replay."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "py4gw" / "gwwb.py"
FILE_SHA = "26613b0565bf769d8bd843a3432ea3b766c0f11743454d35984016cf0208d7c1"


def load_script():
    spec = importlib.util.spec_from_file_location("gwwb_synthetic", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def replay(path):
    return subprocess.run(
        ["cargo", "run", "--quiet", "--locked", "--offline", "--", "replay", str(path)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )


class ScriptTests(unittest.TestCase):
    def setUp(self):
        self.script = load_script()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.script.DEFAULT_DIR = self.directory

    def test_callback_idempotent_and_repeatable_across_loads(self):
        with patch.object(self.script, "export", wraps=self.script.export) as export:
            first = self.script.main()
            self.assertEqual(self.script.main(), first)
            export.assert_called_once()
        data = first.read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), FILE_SHA)
        self.assertEqual(load_script().export(self.directory), first)
        self.assertEqual(self.script.export(self.directory / "second").read_bytes(), data)
        self.assertNotIn(b"TEST_ONLY", data)
        self.assertNotIn(b"private", data)
        self.assertNotIn(b"\r", data)
        rows = [json.loads(line) for line in data.splitlines()]
        self.assertEqual([r["kind"] for r in rows], ["begin", "observation", "gap", "observation", "end"])
        self.assertEqual(rows[1]["z"], 0)
        self.assertIsNone(rows[3]["z"])

    def test_extra_fields_are_dropped_before_any_file_write(self):
        events = list(self.script.synthetic_events())
        for event in events:
            event.update(chat="FAKE_SENTINEL", account={"text": "FAKE_SENTINEL"}, other=object())
        with patch.object(self.script, "synthetic_events", return_value=events):
            data = self.script.encode_fixture()
        self.assertNotIn(b"FAKE_SENTINEL", data)
        self.assertEqual(hashlib.sha256(data).hexdigest(), FILE_SHA)

    def test_invalid_input_never_publishes(self):
        for index, field, value in [
            (0, "native_id", True), (0, "x", float("nan")), (0, "z", float("inf")),
            (0, "dialogue_ref", "FAKE_SENTINEL"), (0, "generation", 0), (0, "plane", -1),
            (0, "kind", "FAKE_SENTINEL"), (1, "until_ms", 100), (2, "t_ms", 299),
            (2, "t_ms", 2**64), (2, "y", 2**53 + 1),
        ]:
            with self.subTest(field=field, value=value):
                events = list(self.script.synthetic_events())
                events[index][field] = value
                with patch.object(self.script, "synthetic_events", return_value=events):
                    with self.assertRaises(ValueError) as error:
                        self.script.main()
                self.assertNotIn("FAKE_SENTINEL", str(error.exception))
                self.assertEqual(list(self.directory.iterdir()), [])

    def test_sync_and_publication_failure_then_recovery(self):
        for name in ("fsync", "link"):
            with patch.object(self.script.os, name, side_effect=OSError("simulated failure")):
                with self.assertRaises(OSError):
                    self.script.main()
            self.assertEqual(list(self.directory.iterdir()), [])
        orphan = self.directory / "earlier.part"
        orphan.write_bytes(b"interrupted")
        self.assertEqual(self.script.main().read_bytes(), self.script.encode_fixture())
        self.assertEqual(orphan.read_bytes(), b"interrupted")

    def test_no_overwrite_even_for_same_size_damage(self):
        target = self.script.export(self.directory)
        for data in [b"cut", b"!" * len(self.script.encode_fixture())]:
            target.write_bytes(data)
            with self.assertRaises(FileExistsError):
                self.script.main()
            self.assertEqual(target.read_bytes(), data)
            self.assertEqual(list(self.directory.iterdir()), [target])

    def test_concurrent_publication(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            paths = list(pool.map(self.script.export, [self.directory] * 8))
        self.assertEqual(set(paths), set(self.directory.iterdir()))
        self.assertEqual(len(set(paths)), 1)
        self.assertEqual(paths[0].read_bytes(), self.script.encode_fixture())

    def test_simulation_tracks_generation_and_preserves_ties(self):
        first = next(self.script.synthetic_events())
        events = [
            first, dict(first, x=15), dict(first, generation=2, x=-1.125, t_ms=10),
            dict(first, instance=2, t_ms=11, z=None),
        ]
        path = self.script.export_simulation(self.directory, 17, iter(events))
        self.assertNotIn(b"TEST_ONLY", path.read_bytes())
        result = replay(path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SYN-LOCAL-17 | simulation", result.stdout)
        self.assertIn("#2 0ms observation track=1/42/1 x=15", result.stdout)
        self.assertIn("#3 10ms observation track=1/42/2 x=-1.125", result.stdout)
        self.assertIn("4 events | 3 tracks | 0 gaps", result.stdout)
        self.assertNotIn("TEST_ONLY", result.stdout + result.stderr)

    def test_fractional_coordinates_round_trip_exactly(self):
        rng = random.Random(42)
        values = [rng.uniform(-1000, 1000) for _ in range(1000)]
        row = next(self.script.synthetic_events())
        path = self.script.export_simulation(self.directory, 42, (dict(row, x=x) for x in values))
        result = replay(path)
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = [float(line.split(" x=")[1].split()[0])
                  for line in result.stdout.splitlines() if " x=" in line]
        self.assertEqual(len(values), len(actual))
        self.assertEqual(sum(a != b for a, b in zip(values, actual)), 0)

    def test_simulation_rejects_empty_oversize_and_invalid_ids(self):
        for number in [0, -1, True, 2**64, "../FAKE_SENTINEL"]:
            with self.assertRaises(ValueError):
                self.script.export_simulation(self.directory, number, self.script.synthetic_events())
        with self.assertRaises(ValueError):
            self.script.export_simulation(self.directory, 1, [])
        with patch.object(self.script, "MAX_BYTES", 500):
            with self.assertRaises(ValueError):
                self.script.export_simulation(self.directory, 1, self.script.synthetic_events())
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_offline_round_trip(self):
        path = self.script.main()
        result = replay(path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, replay(path).stdout)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[1], "#1 0ms observation track=1/42/1 x=12.25 y=-8.5 z=0 plane=0 dialogue=7")
        self.assertEqual(lines[2], "#2 gap [100, 300)ms")
        self.assertEqual(lines[3], "#3 300ms observation track=2/42/1 x=-3.75 y=8 z=unknown plane=unknown dialogue=unknown")
        self.assertIn("3 events | 2 tracks | 1 gaps", lines[4])
        path.write_bytes(path.read_bytes().replace(b'"z":0', b'"z":"FAKE_SENTINEL"'))
        result = replay(path)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn("Line 2", result.stderr)
        self.assertNotIn("FAKE_SENTINEL", result.stderr)
