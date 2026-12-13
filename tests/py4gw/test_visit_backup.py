"""SYN-BACKUP-01-v1. Two local plans, no collection, network or host."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
import visit_backup as backup
from atlas_demo import create_demo
from WorldBuilder.gwwb_world.atlas import build_board
from WorldBuilder.gwwb_world.visit import encode_visit


def files(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class VisitBackupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = self.root / "PRIVATE_SEED"
        self.visits = self.plan / "synthetic"
        self.visits.mkdir(parents=True)
        self.snapshot = self.root / "backup"
        self.restored = self.root / "restored"
        self.first = self.visits / "12-npc-1-1.json"
        (self.plan / "plan.json").write_bytes((TOOLS / "WorldBuilder" / "plan.example.json").read_bytes())
        self.observation = dict(local_id=42, model_id=None, x=1, y=2, z=None, plane=0, dialogue_ref=None)
        self.first.write_bytes(self.visit())

    def visit(self, source="synthetic", map_id=12):
        return encode_visit((map_id, "npc", 1, 1), source, 0,
                            [dict(t_ms=0, observations=[self.observation])])

    def cli(self, *args, status=0):
        result = subprocess.run([sys.executable, "-B", str(TOOLS / "visit_backup.py"), *args],
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, status)
        self.assertNotIn(b"PRIVATE_SEED", result.stdout + result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)
        return result.stdout.strip()

    def test_cli_full_demo_replay_and_identical_second_backup(self):
        demo = self.root / "demo"
        original = create_demo(demo)
        digest = self.cli("create", demo, self.snapshot).decode("ascii")
        self.assertEqual(digest, sha256((self.snapshot / "manifest.json").read_bytes()).hexdigest())
        self.assertTrue(self.cli("verify", self.snapshot, digest).endswith(b"7"))
        self.assertTrue(self.cli("restore", self.snapshot, self.restored, digest).endswith(b"7"))
        self.assertEqual(files(demo / "synthetic"), files(self.restored / "synthetic"))
        replay = build_board(self.restored, "synthetic", self.root / "Atlas.html")
        for field in ("digests", "visits", "missing", "planned", "analysis", "quality"):
            self.assertEqual(original[field], replay[field])
        second = self.root / "second"
        self.assertEqual(backup.create(self.restored, second), digest)
        self.assertEqual(files(self.snapshot), files(second))

    def test_v1_privacy_allowlist_missing_jobs_and_preservation(self):
        for name in ("owner.key", "settings.json", "synthetic/12-npc-1-1.claim",
                     "synthetic/12-npc-1-1.lock", "synthetic/tmp.part", "py4gw-reforged/12-npc-1-1.json",
                     "partial/unsent.json", "journal/active.jsonl", "conflicts/other.json"):
            path = self.plan / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"PRIVATE_SEED")
        before = files(self.plan)
        digest = backup.create(self.plan, self.snapshot)
        self.assertEqual(backup.restore(self.snapshot, self.restored, digest), 1)
        self.assertEqual(files(self.plan), before)
        self.assertEqual(len(files(self.snapshot)), 2)
        self.assertEqual(len(files(self.restored)), 2)
        self.assertNotIn(b"PRIVATE_SEED", b"".join(files(self.snapshot).values()))
        self.assertEqual((self.restored / "synthetic" / self.first.name).read_bytes(), self.visit())
        self.assertEqual(json.loads((self.restored / "plan.json").read_bytes()),
                         json.loads((self.plan / "plan.json").read_bytes()))

    def test_invalid_source_assignment_or_orphan_is_never_promoted(self):
        for invalid in (self.visit("py4gw-reforged"), self.visit(map_id=15), b"PRIVATE_SEED"):
            self.first.write_bytes(invalid)
            self.cli("create", self.plan, self.snapshot, status=1)
            self.assertFalse(self.snapshot.exists())
        self.first.write_bytes(self.visit())
        (self.visits / "unplanned.json").write_bytes(self.visit(map_id=15))
        with self.assertRaises(ValueError):
            backup.create(self.plan, self.snapshot)
        self.assertFalse(self.snapshot.exists())

    def test_tampering_missing_objects_and_extra_files_fail_before_restore(self):
        digest = backup.create(self.plan, self.snapshot)
        obj, = (self.snapshot / "objects").iterdir()
        obj.write_bytes(self.visit(map_id=15))
        self.cli("restore", self.snapshot, self.restored, digest, status=1)
        obj.unlink()
        self.cli("verify", self.snapshot, digest, status=1)
        obj.write_bytes(self.visit())
        (self.snapshot / "owner.key").write_bytes(b"PRIVATE_SEED")
        self.cli("restore", self.snapshot, self.restored, digest, status=1)
        self.assertFalse(self.restored.exists())

    def test_manifest_digest_schema_duplicates_and_no_user_paths(self):
        digest = backup.create(self.plan, self.snapshot)
        manifest = self.snapshot / "manifest.json"
        original = json.loads(manifest.read_bytes())
        jobs = original["jobs"]
        with self.assertRaises(ValueError):
            backup.verify(self.snapshot, "0" * 64)
        for change in (dict(version=True), dict(jobs=jobs * 2), dict(extra="PRIVATE_SEED"),
                       dict(source="py4gw-reforged"), dict(jobs=[[jobs[0][0], "../PRIVATE_SEED"]]),
                       dict(jobs=[[[15, "npc", 1, 1], jobs[0][1]]])):
            raw = json.dumps(dict(original, **change), sort_keys=True, separators=(",", ":")).encode()
            manifest.write_bytes(raw)
            for expected in (digest, sha256(raw).hexdigest()):
                with self.assertRaises(ValueError):
                    backup.restore(self.snapshot, self.restored, expected)
            self.assertFalse(self.restored.exists())

    def test_failure_during_publication_leaves_no_completed_or_partial_board(self):
        for action in ("create", "restore"):
            with self.subTest(action=action):
                if action == "restore":
                    digest = backup.create(self.plan, self.snapshot)
                with patch("os.fsync", side_effect=[None, OSError("disk full")]):
                    with self.assertRaises(OSError):
                        if action == "create":
                            backup.create(self.plan, self.snapshot)
                        else:
                            backup.restore(self.snapshot, self.restored, digest)
                self.assertFalse((self.snapshot if action == "create" else self.restored).exists())
        self.assertEqual(backup.restore(self.snapshot, self.restored, digest), 1)

    def test_rejects_replaced_source_and_oversized_canonical_plan(self):
        publish = backup._publish

        def changed(path, data):
            publish(path, data)
            self.observation["x"] = 99
            self.first.write_bytes(self.visit())

        with patch.object(backup, "_publish", changed):
            with self.assertRaises(ValueError):
                backup.create(self.plan, self.snapshot)
        self.assertFalse(self.snapshot.exists())
        # Simulate a future normalizer whose output exceeds the reader's limit.
        with patch.object(backup, "_json", return_value=b"x" * (1024 * 1024 + 1)):
            with self.assertRaises(ValueError):
                backup.create(self.plan, self.snapshot)
        self.assertFalse(self.snapshot.exists())

    def test_rejects_windows_aliases_devices_suffixes_and_streams(self):
        for name in ("NUL", "COM1.json", "file:stream", "copy.", "copy ", "CON.txt", "a\\b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                backup._safe_name(name)
        for name in ("NUL", "COM1.json", "file:stream", "copy.", "copy ", "CON.txt"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                backup.create(self.plan, self.root / name)

    def test_no_overwrite_even_empty_or_concurrent_and_no_nested_destination(self):
        digest = backup.create(self.plan, self.snapshot)
        self.restored.mkdir()
        with self.assertRaises(FileExistsError):
            backup.restore(self.snapshot, self.restored, digest)
        self.restored.rmdir()
        with self.assertRaises(ValueError):
            backup.create(self.plan, self.plan / "nested")
        with self.assertRaises(FileExistsError):
            backup.create(self.plan, self.snapshot)
        with ThreadPoolExecutor(2) as pool:
            requests = [pool.submit(backup.restore, self.snapshot, self.restored, digest) for _ in range(2)]
            self.assertCountEqual([type(r.exception()) for r in requests], [type(None), FileExistsError])
        self.assertEqual((self.restored / "synthetic" / self.first.name).read_bytes(), self.visit())
