"""SYN-VISIT-01-v1. No host, shared drive or game data."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"))
from gwwb_world.visit import MAX_BYTES, encode_visit, save_visit, validate_visit

JOB = (7, "npc", 2, 3)
SOURCE = "synthetic"
SHA = "b84fa70792e8df49031986a9ee617742153984fd5f993008d30b5c5cea025fdb"


def observation(**changes):
    row = dict(local_id=1, model_id=42, x=2.25, y=-1, z=0, plane=None, dialogue_ref=None)
    row.update(changes)
    return row


def sample(t, *rows):
    return dict(t_ms=t, observations=list(rows))


class VisitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "visits"
        self.samples = [sample(0, observation()), sample(25)]
        self.data = encode_visit(JOB, SOURCE, 25, self.samples)

    def rejected(self, function, *args):
        with self.assertRaises(ValueError) as error:
            function(*args)
        self.assertNotIn("FAKE_PRIVATE", str(error.exception))

    def test_repeatable_offline_round_trip(self):
        self.assertEqual(hashlib.sha256(self.data).hexdigest(), SHA)
        path = save_visit(self.directory, self.data)
        self.assertEqual(path.name, SHA + ".json")
        record = validate_visit(path.read_bytes(), JOB, SOURCE)
        self.assertEqual(record["samples"], self.samples)
        self.assertEqual(encode_visit(JOB, SOURCE, 25, record["samples"]), self.data)
        reverse = dict(reversed(list(observation().items())))
        self.assertEqual(encode_visit(JOB, SOURCE, 25, [sample(0, reverse), sample(25)]), self.data)

    def test_sources_categories_ties_unknowns_and_local_id_reuse(self):
        for category in ("npc", "gadget", "dialogue"):
            job = (1, category, 1, 2_147_483_647)
            source = "py4gw-reforged"  # Simulated metadata only.
            ref = 9 if category == "dialogue" else None
            samples = [sample(0), sample(0, observation(dialogue_ref=ref, plane=0)),
                       sample(0, observation(dialogue_ref=ref, model_id=None, z=None))]
            data = encode_visit(job, source, 0, samples)
            self.assertEqual(validate_visit(data, job, source)["samples"], samples)

    def test_expected_assignment_is_strict(self):
        for job in ([*JOB], (), (True, "npc", 2, 3), (0, "npc", 2, 3),
                    (7, "FAKE_PRIVATE", 2, 3), (7, [], 2, 3), (7, "npc", 2.0, 3),
                    (7, "npc", 2, 2**31), (7, "npc", 2, False)):
            self.rejected(encode_visit, job, SOURCE, 25, self.samples)
            self.rejected(validate_visit, self.data, job, SOURCE)
        self.rejected(encode_visit, JOB, "FAKE_PRIVATE", 25, self.samples)
        self.rejected(validate_visit, self.data, JOB, "py4gw-reforged")
        for job in ((8, "npc", 2, 3), (7, "gadget", 2, 3), (7, "npc", 1, 3), (7, "npc", 2, 4)):
            self.rejected(validate_visit, self.data, job, SOURCE)

    def test_samples_and_time(self):
        for duration in (-1, True, 25.0, None, 24, 2**64):
            self.rejected(encode_visit, JOB, SOURCE, duration, self.samples)
        for rows in ([], [sample(0)], tuple(self.samples), [None], [dict(t_ms=0, observations=None)],
                     [sample(2, observation()), sample(1)], [sample(0, observation(), observation())],
                     [sample(-1, observation())], [sample(False, observation())], [sample(1.0, observation())]):
            self.rejected(encode_visit, JOB, SOURCE, 25, rows)

    def test_observation_types_and_dialogue(self):
        for field, invalid in {
            "local_id": [None, 0, True, 1.0], "model_id": [0, False, -1],
            "plane": [-1, True, 0.1], "x": [None, float("nan"), True],
            "y": [float("inf"), "FAKE_PRIVATE"], "z": [float("-inf"), False],
            "dialogue_ref": [1, False, "FAKE_PRIVATE"],
        }.items():
            for value in invalid:
                row = observation(**{field: value})
                self.rejected(encode_visit, JOB, SOURCE, 0, [sample(0, row)])
        for ref in (None, 0, True, 2.5):
            self.rejected(encode_visit, (1, "dialogue", 1, 1), SOURCE, 0,
                          [sample(0, observation(dialogue_ref=ref))])

    def test_closed_schema_on_disk_and_in_memory(self):
        for level in range(3):
            record = json.loads(self.data)
            rows = record["samples"]
            target = [record, rows[0], rows[0]["observations"][0]][level]
            target["chat"] = "FAKE_PRIVATE"
            for defect in ("extra", "missing"):
                if defect == "missing":
                    del target["chat"]
                    del target[next(iter(target))]
                data = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
                self.rejected(validate_visit, data, JOB, SOURCE)
                self.rejected(save_visit, self.directory, data)
                if level:
                    self.rejected(encode_visit, JOB, SOURCE, 25, rows)
        self.assertFalse(self.directory.exists())

    def test_noncanonical_invalid_and_oversized_input(self):
        self.assertEqual(MAX_BYTES, 16 * 1024 * 1024)
        for data in (None, b"", bytearray(self.data), b"[]", b"\xff", b"[" * 5000,
                     self.data + b"\n", self.data[:-1], self.data.replace(b'2.25', b'1e400'),
                     self.data.replace(b'"version":1', b'"version":true'),
                     self.data.replace(b'"version":1', b'"version":2'),
                     self.data.replace(b'"version":1', b'"version":"FAKE_PRIVATE","version":1')):
            self.rejected(validate_visit, data, JOB, SOURCE)
        with patch("gwwb_world.visit.MAX_BYTES", len(self.data)):
            self.assertEqual(encode_visit(JOB, SOURCE, 25, self.samples), self.data)
            validate_visit(self.data, JOB, SOURCE)
        with patch("gwwb_world.visit.MAX_BYTES", len(self.data) - 1):
            self.rejected(encode_visit, JOB, SOURCE, 25, self.samples)
            self.rejected(save_visit, self.directory, self.data)
        self.assertFalse(self.directory.exists())

    def test_failed_publication_then_recovery(self):
        for action in ("fsync", "link"):
            with patch("gwwb_world.visit.os." + action, side_effect=OSError("FAKE_PRIVATE")):
                self.rejected(save_visit, self.directory, self.data)
            self.assertEqual(list(self.directory.iterdir()), [])
        orphan = self.directory / "previous.part"
        orphan.write_bytes(b"interrupted")
        target = save_visit(self.directory, self.data)
        self.assertEqual(target.read_bytes(), self.data)
        self.assertEqual(orphan.read_bytes(), b"interrupted")

    def test_existing_damage_is_never_overwritten(self):
        target = save_visit(self.directory, self.data)
        for damage in (b"partial", b"!" * len(self.data), self.data + b"!"):
            target.write_bytes(damage)
            self.rejected(save_visit, self.directory, self.data)
            self.assertEqual(target.read_bytes(), damage)
            self.assertEqual(list(self.directory.iterdir()), [target])

    def test_simultaneous_retries_publish_once(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            paths = list(pool.map(lambda _: save_visit(self.directory, self.data), range(12)))
        self.assertEqual(len(set(paths)), 1)
        self.assertEqual(list(self.directory.iterdir()), [paths[0]])
        self.assertEqual(paths[0].read_bytes(), self.data)
