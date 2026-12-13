"""SYN-PILOT-G-01. Inert kit and two independent fake Reforged hosts."""
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from test_rich_reforged import A, B, base, living
from test_widget import create, fake_library, settle, FOLDER

sys.path.insert(0, str(FOLDER.parent))
import package_pilot
import pilot


class FieldPilotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = self.root / "plan"
        self.kit = self.root / "kit"
        self.now = 0

    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", "-B", str(self.kit / "pilot.py"), *args],
                              cwd=self.root, capture_output=True, timeout=30)

    def test_inert_extracted_kit(self):
        data = package_pilot.build()
        self.assertEqual(package_pilot.build(), data)
        with ZipFile(BytesIO(data)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertFalse(any(Path(p).name in ("settings.json", "owner.key", "plan.json")
                                 for p in archive.namelist()))
            archive.extractall(self.kit)
        args = ("prepare", str(self.plan), "--map-id", "12", "--local-names")
        response = self.cli(*args)
        self.assertEqual(response.returncode, 0, response.stderr)
        self.assertFalse((self.plan / "settings.json").exists())
        self.assertTrue(json.loads((self.plan / "settings.example.json").read_bytes())["local_names"])
        run = self.cli("report", str(self.plan))
        self.assertEqual(run.returncode, 2)
        self.assertEqual(json.loads(run.stdout)["planned"], 4)
        self.assertFalse((self.plan / pilot.SOURCE).exists())
        self.assertEqual(self.cli(*args).returncode, 1)
        self.assertEqual(self.cli("prepare", "bad", "--map-id", "0").returncode, 1)
        self.assertFalse((self.root / "bad").exists())

    def app(self, name):
        home = self.root / name
        home.mkdir(exist_ok=True)
        (home / "settings.json").write_text(json.dumps(dict(
            source=pilot.SOURCE, team_folder=str(self.plan))), encoding="utf-8")
        h = fake_library()
        h.AgentArray = NS(GetAllyArray=lambda: [A], GetNPCMinipetArray=lambda: [],
                          GetEnemyArray=lambda: [B])
        h.Agent.GetAgentByID = base
        h.Agent.GetLivingAgentByID = {A: living(A, allegiance=1), B: living(B)}.get
        h.Agent.GetEncNameByID = lambda k: [0, 3, 0, 0]
        h.Effects = NS(GetEffects=lambda k: [NS(skill_id=480)] if k == A else [])
        h.Skill = NS(GetID={"Burning": 480}.get)
        h.PySystem = NS(get_tick_count64=lambda: 800000 + self.now)
        h.PyAgentEvents = NS(is_enabled=lambda: True, peek_events=lambda: [])
        with patch.dict(sys.modules, Py4GWCoreLib=h):
            app = create(home)
        self.addCleanup(app.controller.close)
        app.controller.clock = lambda: self.now / 1000
        settle(app)
        return app

    def command(self, app, command, job=None, *, error=False):
        app.controller.command(command, job)
        settle(app)
        self.assertEqual(app.snapshot["error"], error, app.controller.message)

    def test_opt_in_two_homes_disconnect_restart_review_and_damage(self):
        pilot.prepare(self.plan, [12])
        a, b = self.app("A"), self.app("B")
        first = (12, "npc", 1, 1)
        self.command(a, "claim", first)
        self.command(b, "claim", first, error=True)
        self.command(b, "refresh")
        self.assertEqual(b.controller.jobs[first], "busy")
        for i, job in enumerate(list(a.controller.jobs)):
            app = a if job[2] == 1 else b
            if job != first:
                self.command(app, "claim", job)
            self.command(app, "start", job)
            for _ in range(3):
                self.now += 501
                app.update()
            self.assertEqual(app.snapshot["samples"], 4)
            if job == first:
                offline = self.plan.rename(self.root / "offline")
                self.command(a, "stop", error=True)
                self.assertEqual(a.snapshot["pending"], first)
                a.controller.close()
                offline.rename(self.plan)
                a = self.app("A")
                self.command(a, "retry")
            else:
                self.command(app, "stop")
        result = pilot.report(self.plan)
        self.assertEqual((result["verified"], result["planned"]), (4, 4))
        for row in result["missions"]:
            self.assertEqual(row["samples"], 4)
            self.assertEqual(row["positive_observations"]["burning"], 4 if row["category"] == "npc" else 0)
            self.assertEqual(row["named_revisions"], 1)
            self.assertIsNone(row["source_losses"])
        self.assertNotIn(str(A), json.dumps(result))
        part = next((self.plan / pilot.SOURCE).glob("*.gws"))
        part.write_bytes(b"SECRET")
        damaged = pilot.report(self.plan)
        self.assertEqual(damaged["verified"], 3)
        self.assertNotIn("SECRET", json.dumps(damaged))
        self.assertEqual(part.read_bytes(), b"SECRET")
