"""SYN-BACKUP-03. Mixed snapshots, interruption and segment integrity."""

from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
import visit_backup as backup
from WorldBuilder.gwwb_world.segments import inspect_visit, manifest, write_segment
from WorldBuilder.gwwb_world.visit import encode_visit

JOB = (12, "npc", 1, 1)
SOURCE = "synthetic"
SESSION = "b" * 32


def files(root):
    return {f.relative_to(root): f.read_bytes() for f in root.rglob("*") if f.is_file()}


class SegmentBackupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = self.root / "plan"
        self.folder = self.plan / SOURCE
        self.folder.mkdir(parents=True)
        (self.plan / "plan.json").write_bytes((TOOLS / "WorldBuilder" / "plan.example.json").read_bytes())
        self.snapshot = self.root / "backup"
        self.objects = self.snapshot / "objects"
        self.restored = self.root / "restored"
        self.visit = self.folder / "12-npc-1-1.json"
        obs = dict(local_id=1, model_id=2, x=1, y=2, z=None, plane=0, dialogue_ref=None)
        self.samples = [dict(t_ms=t, observations=[obs], quests=None, dialogue=None) for t in (0, 500)]
        self.parts = [write_segment(self.folder, JOB, SOURCE, SESSION, i, [sample])
                      for i, sample in enumerate(self.samples)]
        self.visit.write_bytes(manifest(JOB, SOURCE, SESSION, 500, self.parts, "complete"))
        self.paths = [self.folder / (digest + ".gws") for digest in self.parts]

    def test_roundtrip_v2_v3_and_privacy(self):
        (self.folder / "15-npc-1-1.json").write_bytes(
            encode_visit((15, "npc", 1, 1), SOURCE, 500, self.samples))
        original = files(self.folder)
        # A previous interrupted transfer can leave an unreferenced object in
        # the source. It must not be copied by scanning every .gws file.
        (self.folder / ("f"*64 + ".gws")).write_bytes(b"PRIVATE")
        digest = backup.create(self.plan, self.snapshot)
        self.assertEqual(backup.verify(self.snapshot, digest), 2)
        self.assertEqual(len(list(self.objects.iterdir())), 4)
        self.assertNotIn(b"PRIVATE", b"".join(files(self.snapshot).values()))
        self.assertEqual(backup.restore(self.snapshot, self.restored, digest), 2)
        self.assertEqual(files(self.restored / SOURCE), original)
        restored = self.restored / SOURCE / self.visit.name
        record = inspect_visit(restored.read_bytes(), restored.parent, JOB, SOURCE, collect=True)
        self.assertEqual(record["samples"], self.samples)
        duplicate = self.root / "duplicate"
        self.assertEqual(backup.create(self.restored, duplicate), digest)
        self.assertEqual(files(duplicate), files(self.snapshot))

    def test_renamed_partial_wrong_session_or_reordered_segments_never_published(self):
        for session, status, parts in ((SESSION, "partial", self.parts),
                                       ("c"*32, "complete", self.parts),
                                       (SESSION, "complete", self.parts[::-1])):
            self.visit.write_bytes(manifest(JOB, SOURCE, session, 500, parts, status))
            with self.assertRaises(ValueError):
                backup.create(self.plan, self.snapshot)
            self.assertFalse(self.snapshot.exists())

    def test_reject_incomplete_or_extra_objects_before_restore(self):
        digest = backup.create(self.plan, self.snapshot)
        extra = self.objects / ("e"*64 + ".gws")
        extra.write_bytes(b"PRIVATE")
        with self.assertRaises(ValueError):
            backup.restore(self.snapshot, self.restored, digest)
        self.assertFalse(self.restored.exists())
        extra.unlink()
        last = self.objects / self.paths[1].name
        last.write_bytes(self.paths[0].read_bytes())
        with self.assertRaises(ValueError):
            backup.verify(self.snapshot, digest)
        last.unlink()
        with self.assertRaises(ValueError):
            backup.restore(self.snapshot, self.restored, digest)
        self.assertFalse(self.restored.exists())

    def test_failure_after_first_segment_cleans_unpublished_destinations(self):
        publish = backup._publish

        def fail_second(path, data):
            if path.name == self.paths[1].name:
                raise OSError("disk full")
            publish(path, data)

        with patch.object(backup, "_publish", fail_second):
            with self.assertRaises(OSError):
                backup.create(self.plan, self.snapshot)
        self.assertFalse(self.snapshot.exists())
        digest = backup.create(self.plan, self.snapshot)
        with patch.object(backup, "_publish", fail_second):
            with self.assertRaises(OSError):
                backup.restore(self.snapshot, self.restored, digest)
        self.assertFalse(self.restored.exists())
        self.assertEqual(backup.restore(self.snapshot, self.restored, digest), 1)

    def test_replacement_during_copy_detected_before_publication(self):
        publish = backup._publish

        def changed(path, data):
            publish(path, data)
            if path.name == self.paths[0].name:
                self.paths[0].write_bytes(b"PRIVATE")

        with patch.object(backup, "_publish", changed):
            with self.assertRaises(ValueError):
                backup.create(self.plan, self.snapshot)
        self.assertFalse(self.snapshot.exists())

    def test_partial_with_matching_outer_digest_still_fails_restore(self):
        digest = backup.create(self.plan, self.snapshot)
        data = manifest(JOB, SOURCE, SESSION, 500, self.parts, "partial")
        altered = sha256(data).hexdigest()
        obj, = self.objects.glob("*.json")
        obj.unlink()
        (self.objects / (altered + ".json")).write_bytes(data)
        index = self.snapshot / "manifest.json"
        record = json.loads(index.read_bytes())
        record["jobs"][0][1] = altered
        raw = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
        index.write_bytes(raw)
        self.assertNotEqual(digest, sha256(raw).hexdigest())
        with self.assertRaises(ValueError):
            backup.restore(self.snapshot, self.restored, sha256(raw).hexdigest())
        self.assertFalse(self.restored.exists())
