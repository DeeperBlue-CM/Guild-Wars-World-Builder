"""SYN-DESTINATION-01. Windows spelling changes and local queue isolation."""

from hashlib import sha256
import json
import ntpath
from pathlib import Path, PureWindowsPath
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"))
from gwwb_world import _destination_key, create
from gwwb_world.controller import SessionBusy
from gwwb_world.visit import encode_visit, save_visit


class DestinationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "Client"
        self.home.mkdir()
        self.team = Path(tmp.name) / "CaseFiles"
        self.alias = self.team.with_name("casefiles")
        self.parent = self.home / "visits" / "synthetic"
        # Exercise Windows lexical semantics even on a case-sensitive CI host.
        windows = patch("gwwb_world.os", SimpleNamespace(path=ntpath))
        windows.start()
        self.addCleanup(windows.stop)
        for root in (self.team, self.alias):
            root.mkdir(exist_ok=True)
            (root / "plan.json").write_bytes(b'{"version":1,"jobs":[]}')

    def open(self, root):
        config = dict(team_folder=str(root), source="synthetic")
        (self.home / "settings.json").write_text(json.dumps(config), encoding="utf-8")
        controller = create(self.home).controller
        self.addCleanup(controller.close)
        controller.request[1].result(timeout=5)
        controller.tick()
        return controller

    def old_pending(self, root, x):
        digest = sha256(str(root).encode("utf-8")).hexdigest()[:20]
        observation = dict(local_id=1, model_id=2, x=x, y=4, z=None, plane=None, dialogue_ref=None)
        data = encode_visit((12, "npc", 1, 1), "synthetic", 0,
                            [dict(t_ms=0, observations=[observation])])
        return save_visit(self.parent / digest / "pending", data)

    def test_windows_key_is_lexical_and_preserves_distinct_destinations(self):
        with patch.object(Path, "resolve", side_effect=AssertionError("unexpected path resolution")):
            normal = _destination_key(PureWindowsPath(r"C:\Demo\Plan"))
            self.assertEqual(normal, _destination_key(PureWindowsPath("c:/demo/other/../plan")))
            self.assertNotEqual(normal, _destination_key(PureWindowsPath(r"C:\Demo\PlanB")))
            self.assertNotEqual(normal, _destination_key(PureWindowsPath(r"D:\Demo\Plan")))

    def test_new_aliases_share_a_lock_and_folder(self):
        controller = self.open(self.team)
        with self.assertRaises(SessionBusy):
            self.open(self.alias)
        controller.close()
        reopened = self.open(self.alias)
        self.assertEqual(reopened.directory, controller.directory)
        self.assertIsNone(reopened.pending)

    def test_legacy_reopens_under_changed_case_without_moving_or_submitting(self):
        original = self.old_pending(self.team, 10)
        before = original.read_bytes()
        controller = self.open(self.team)
        self.assertEqual(controller.pending_path, original)
        controller.close()
        restored = self.open(self.alias)
        self.assertEqual(restored.pending_path, original)
        self.assertEqual(restored.payload, before)
        self.assertEqual(original.read_bytes(), before)
        self.assertFalse((self.team / "synthetic").exists())
        binding, = self.parent.glob("*.binding")
        self.assertNotIn(b"CaseFiles", binding.read_bytes())
        self.assertNotIn((self.home / "owner.key").read_bytes(), binding.read_bytes())

    def test_two_legacy_queues_share_exclusion_but_never_merge(self):
        first = self.old_pending(self.team, 10)
        second = self.old_pending(self.alias, 20)
        a = self.open(self.team)
        self.assertEqual(a.pending_path, first)
        with self.assertRaises(SessionBusy):
            self.open(self.alias)
        a.close()
        b = self.open(self.alias)
        self.assertEqual(b.pending_path, second)
        self.assertTrue(first.exists())
        self.assertNotEqual(first.read_bytes(), second.read_bytes())

    def test_wrong_binding_never_restores_another_destination(self):
        old = self.old_pending(self.team, 10)
        self.open(self.team).close()
        other = self.team.with_name("Different")
        other.mkdir()
        (other / "plan.json").write_bytes(b'{"version":1,"jobs":[]}')
        self.assertIsNone((c := self.open(other)).pending)
        c.close()
        first = self.parent / (_destination_key(self.team) + ".binding")
        dest = self.parent / (_destination_key(other) + ".binding")
        original = dest.read_bytes()
        dest.write_bytes(first.read_bytes())
        with self.assertRaisesRegex(ValueError, "destination binding"):
            self.open(other)
        self.assertTrue(old.exists())
        dest.write_bytes(original)
        self.assertIsNone(self.open(other).pending)
