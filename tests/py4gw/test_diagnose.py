"""SYN-PILOT-H-01. Read-only inspection of synthetic private homes."""
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from test_rich_reforged import A, RichReforged, base, living
from test_widget import FOLDER, fake_library

sys.path.insert(0, str(FOLDER.parent))
import package_pilot
import pilot
import rich_demo


class DiagnoseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "PRIVATE"
        self.board = self.home / "plans" / pilot.SOURCE
        self.board.parent.mkdir(parents=True)
        pilot.prepare(self.board, [12])
        self.settings = self.home / "settings.json"
        self.settings.write_bytes((self.board / "settings.example.json").read_bytes())
        self.bucket = self.home / "visits" / pilot.SOURCE / ("a" * 20)

    def cli(self, expected, path=None, *, script=pilot.__file__):
        def snapshot():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) if p.is_file() else None
                    for p in self.home.rglob("*")}

        before = snapshot()
        run = subprocess.run([sys.executable, "-I", "-B", script, "diagnose",
                              path or self.home], capture_output=True, timeout=30)
        self.assertEqual(snapshot(), before)
        self.assertEqual(run.returncode, expected, run.stderr)
        for marker in (b"PRIVATE", b"620011", b"a" * 20, b"owner.key", b".json"):
            self.assertNotIn(marker, run.stdout + run.stderr)
        return json.loads(run.stdout) if run.stdout else None

    def test_extracted_kit_ignores_simulation_queue(self):
        kit = self.home.parent / "kit"
        with ZipFile(BytesIO(package_pilot.build())) as archive:
            archive.extractall(kit)
        self.settings.write_text(json.dumps(dict(source="synthetic", team_folder=None)))
        simulated = self.home / "visits" / "synthetic" / self.bucket.name / "pending"
        simulated.mkdir(parents=True)
        (simulated / "PRIVATE.json").write_bytes(b"PRIVATE")
        summary = self.cli(2, script=kit / "pilot.py")
        self.assertEqual(summary["settings"], "synthetic")
        self.assertEqual(summary["stage"], "plan_only")
        self.assertEqual(summary["traces"]["pending"], 0)

    def test_setup_and_initialization_markers(self):
        initial = self.cli(2)
        self.assertEqual(initial["stage"], "plan_only")
        self.assertEqual(initial["deposits"]["missing"], 4)
        (self.home / "owner.key").write_bytes(b"PRIVATE")
        self.assertEqual(self.cli(2)["stage"], "owner_only")
        self.bucket.mkdir(parents=True)
        self.assertEqual(self.cli(2)["stage"], "initialized")

    def test_no_recovery_or_read_of_local_artifacts(self):
        for item in ("journal/a.jsonl", "journal/b.damaged", "journal/c.context",
                     "pending/d.json", "partial/e.json", "conflicts/f.json", "Atlas.html"):
            path = self.bucket / item
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"PRIVATE")
        other = self.bucket.with_name("b" * 20)
        other.mkdir()
        (other / "Atlas.html").write_bytes(b"PRIVATE")
        summary = self.cli(2)
        self.assertEqual(summary["stage"], "local_traces")
        self.assertEqual(summary["traces"], dict(journals=1, context_only=1, damaged=1,
                                                pending=1, partial=1, conflicts=1,
                                                destinations=2, atlases=2))
        with patch.object(Path, "open", side_effect=AssertionError):
            self.assertEqual(pilot._traces(self.home), summary["traces"])

    def test_complete_replay_and_corruption(self):
        def record(context, count):
            host = RichReforged(fake_library().Map, SimpleNamespace(GetEnemyArray=lambda: [A]),
                                SimpleNamespace(GetAgentByID=base, GetLivingAgentByID=living), None)
            rich_demo.record(self.board, (12, "enemy", context, 1), host, count)

        record(1, 3)
        self.assertEqual(self.cli(0)["stage"], "verified")
        record(2, 1)
        self.assertEqual(self.cli(2)["deposits"]["check_timing"], 1)
        directory = self.board / pilot.SOURCE
        digest = json.loads((directory / "12-enemy-1-1.json").read_bytes())["segments"][0]
        (directory / (digest + ".gws")).write_bytes(b"PRIVATE")
        failed = self.cli(2)
        self.assertEqual(failed["stage"], "review_deposits")
        self.assertEqual(failed["deposits"], dict(check_timing=1, missing=2, invalid=1, verified=0))

    def test_shared_board_never_queried_and_missing_is_unknown(self):
        self.settings.write_text(json.dumps(dict(source=pilot.SOURCE, team_folder=str(self.board))))
        with patch.object(pilot, "report", side_effect=AssertionError):
            summary = pilot.diagnose(self.home)
        self.assertEqual(summary["plan"], "shared_unchecked")
        self.assertIsNone(summary["deposits"])
        self.settings.unlink()
        (self.board / "plan.json").unlink()
        empty = self.cli(2)
        self.assertEqual((empty["settings"], empty["plan"]), ("missing", "missing"))
        self.assertIsNone(empty["deposits"])
        self.settings.write_bytes(b"PRIVATE")
        (self.board / "plan.json").write_bytes(b"PRIVATE")
        invalid = self.cli(2)
        self.assertEqual((invalid["settings"], invalid["plan"]), ("invalid", "invalid"))

    def test_refuse_ambiguous_or_missing_roots(self):
        self.assertIsNone(self.cli(1, self.home / "missing"))
        self.assertIsNone(self.cli(1, Path("PRIVATE")))
        self.assertIsNone(self.cli(1, self.home / ".." / "PRIVATE"))
        self.bucket.parent.mkdir(parents=True)
        self.bucket.write_bytes(b"PRIVATE")
        self.assertIsNone(self.cli(1))
