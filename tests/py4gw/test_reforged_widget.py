"""SYN-REFORGED-ZIP-F-01 and SYN-REFORGED-ZIP-G-01. Run the extracted widget."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, call, patch
from zipfile import ZipFile

from test_package import load
from test_reforged_conditions import CATALOG
from test_reforged_names import TABLE, encoded
from test_rich_reforged import A, B, base, living, dialogue
from test_widget import fake_library, ROOT, FOLDER, JOB

ORIGIN = 8601234000


class _PackagedVisit(unittest.TestCase):
    def open_widget(self, *, local_names=None):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name) / "GWWB"
        home.mkdir()
        self.plan = (home / "plans" / "py4gw-reforged" if local_names is None
                     else Path(temp.name) / "shared")
        self.plan.mkdir(parents=True)
        (self.plan / "plan.json").write_bytes((FOLDER / "plan.example.json").read_bytes())
        settings = dict(source="py4gw-reforged", team_folder=None, quest_ids=[44])
        if local_names is not None:
            settings.update(team_folder=str(self.plan), local_names=local_names)
        (home / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        self.host = h = fake_library()
        self.ms = self.wall = 0
        self.queue = []
        h.PySystem = NS(get_tick_count64=lambda: ORIGIN + self.ms)
        h.PyAgentEvents = NS(is_enabled=lambda: True, peek_events=lambda: self.queue)
        h.AgentArray = NS(GetNPCMinipetArray=lambda: [A, B])
        h.Agent.GetAgentByID = base
        self.npc = living(A, allegiance=6, has_quest=True)
        h.Agent.GetLivingAgentByID = {A: self.npc, B: living(B, allegiance=6, login_number=5)}.get
        h.Dialog = NS(get_active_dialog=lambda: dialogue(A, authoritative=True),
                      get_active_dialog_buttons=lambda: [NS(dialog_id=8, native=None)])
        h.Quest = NS(GetActiveQuest=lambda: 44, IsQuestCompleted=lambda i: self.ms > 600)
        for context in (patch.dict(os.environ, LOCALAPPDATA=temp.name),
                        patch.dict(sys.modules, Py4GWCoreLib=h)):
            context.start()
            self.addCleanup(context.stop)
        if local_names is not None:
            self.configure_profiles(h)
        for name in list(sys.modules):
            if name == "_gwwb_world" or name.startswith("_gwwb_world."):
                del sys.modules[name]
        data = load("widget_packer", FOLDER.parent / "package_widget.py").build()
        with ZipFile(BytesIO(data)) as archive:
            archive.extractall(temp.name)
        self.entry = load("reforged_zip", Path(temp.name) / "Widgets/WorldBuilder/GWWB.py")
        self.entry.on_enable()
        self.addCleanup(self.entry.on_disable)
        self.app = self.entry._app.open_legacy()
        self.c = self.app.controller
        self.c.clock = lambda: self.wall / 1000
        self.drain()
        self.act("claim", JOB)
        self.act("start", JOB)
        self.entry.update()
        self.assertEqual(self.c.frames, 1)

    def drain(self):
        while self.c.request:
            self.c.request[1].exception(timeout=15)
            self.entry.update()

    def act(self, action, job=None):
        self.app.actions.append((action, job))
        self.entry.update()
        self.drain()
        self.assertFalse(self.app.snapshot["error"], self.c.message)


class ReforgedWidgetTests(_PackagedVisit):
    def setUp(self):
        self.open_widget()

    def test_silent_npc_without_quest_survives_deposit_and_atlas(self):
        self.npc.has_quest = False
        self.host.Dialog.get_active_dialog = lambda: None
        for tick in (501, 1001, 1501):
            self.ms = self.wall = tick
            self.entry.update()
        self.act("stop")
        self.act("atlas")
        page = (self.c.directory / "Atlas.html").read_text(encoding="utf-8")
        data = page.split('<script id="data" type="application/json">')[1].split("</script>")[0]
        visit, = json.loads(data)["visits"]
        self.assertEqual(len(visit["rich"]), 4)
        for frame in visit["rich"]:
            entry, = frame["entities"]
            self.assertEqual((entry["local_id"], entry["state"]["allegiance"]), (1, 6))
        self.assertEqual([len(x["interactions"]) for x in visit["rich"]], [1, 0, 0, 0])
        for value in ("PRIVATE", str(A), str(B)):
            self.assertNotIn(value, data)

    def test_from_host_to_atlas_and_rust(self):
        self.ms = self.wall = 501
        impact = (ORIGIN + 250, 30, A, 0, 0, -0.1)
        self.queue.extend([impact, impact, (ORIGIN + 251, 30, B, 0, A, -0.2)])
        self.npc.is_bleeding = True
        self.entry.update()
        self.ms = self.wall = 1001
        self.entry.update()
        self.act("stop")
        self.assertEqual(self.c.jobs[JOB], "submitted")
        self.act("atlas")
        path, = (self.plan / "py4gw-reforged").glob("*.json")
        manifest = json.loads(path.read_bytes())
        self.assertEqual(manifest["version"], 4)
        blob = (path.parent / (manifest["segments"][0] + ".gws")).read_bytes()
        page = (self.c.directory / "Atlas.html").read_text(encoding="utf-8")
        payload = page.split('<script id="data" type="application/json">')[1].split("</script>")[0]
        for marker in (str(A), str(B), str(ORIGIN), "PRIVATE"):
            self.assertNotIn(marker.encode(), blob)
            self.assertNotIn(marker, payload)
        visit, = json.loads(payload)["visits"]
        first, second, third = visit["rich"]
        self.assertEqual([x["t_ms"] for x in visit["rich"]], [0, 500, 1000])
        self.assertEqual(first["entities"][0]["change"]["values"]["primary"], 7)
        self.assertTrue(second["entities"][0]["state"]["bleeding"])
        self.assertEqual([len(x["entities"]) for x in visit["rich"]], [1, 1, 1])
        self.assertEqual([len(x["interactions"]) for x in visit["rich"]], [1, 0, 0])
        self.assertEqual([q["state"] for x in visit["rich"] for q in x["quests"]],
                         ["active", "completed"])
        self.assertEqual([len(x["window"]["events"]) for x in visit["rich"]], [0, 2, 0])
        self.assertEqual(second["window"]["events"][0]["t_ms"], 250)
        result = subprocess.run(["cargo", "run", "--quiet", "--offline", "--locked", "--",
                                 "visit", str(path)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("3 samples | 3 observations", result.stdout)

    def check_break(self):
        self.entry.update()
        self.drain()
        self.assertIsNone(self.c.active)
        self.assertEqual(self.c.jobs[JOB], "mine")
        self.assertFalse(list((self.plan / "py4gw-reforged").glob("*.json")))
        path, = (self.c.directory / "partial").glob("*.json")
        self.assertEqual(json.loads(path.read_bytes())["status"], "partial")

    def test_map_changes_during_capture(self):
        self.ms = self.wall = 501
        self.host.AgentArray.GetNPCMinipetArray = self.move
        self.check_break()

    def move(self):
        self.host.Map.GetMapID = lambda: 15
        return [A]

    def test_frozen_source_clock(self):
        self.wall = 1501
        self.check_break()

    def test_clock_reversal(self):
        self.wall, self.ms = 501, -1
        self.check_break()


class ProfileZipTests(_PackagedVisit):
    label = "Guide fictif Zéphyr"
    other = "Autre guide fictif"
    refs = dict(blindness=479, burning=480, disease=483, dazed=485, weakness=486, cracked_armor=2077)

    def configure_profiles(self, h):
        h.AgentArray = NS(GetAllyArray=lambda: [A, B], GetNPCMinipetArray=lambda: [])
        self.npc = living(A, allegiance=1, weapon_type=7, weapon_item_type=27,
                          weapon_item_id=43101, offhand_item_type=24, offhand_item_id=43102)
        h.Agent.GetLivingAgentByID = {A: self.npc, B: living(B, allegiance=1, login_number=5)}.get
        h.Agent.GetEncNameByID = Mock(return_value=encoded(0x0300))
        h.Agent.GetNameByID = Mock(side_effect=RuntimeError("PRIVATE"))
        self.decode = Mock(return_value=self.label)
        sys.modules[TABLE] = NS(_string_table_loaded=True, _decode_codepoints_segment=self.decode)
        h.Skill = NS(GetID=CATALOG.get)
        self.effects = [NS(skill_id=i, agent_id=B, effect_id=620018) for i in CATALOG.values()]
        h.Effects = NS(GetEffects=Mock(side_effect=lambda native: self.effects))
        h.PyItem = NS(PyItem=Mock(side_effect=self.item))

    @staticmethod
    def item(ref):
        return NS(item_id=ref, agent_item_id=ref, equipped=1,
                  item_type=NS(ToInt=lambda: 24 if ref == 43102 else 27),
                  model_file_id={43101: 188, 43102: 211, 43103: 189}[ref],
                  is_inventory_item=False, is_storage_item=False,
                  is_offered_in_trade=False, name="PRIVATE")

    def run_visit(self, enabled, conflicting=False):
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.open_widget(local_names=enabled)
            self.assertTrue(self.c.shared)
            detail = self.c.state()["profile_detail"]
            self.assertEqual(detail, dict(total=1, named=1, main=1, other=1, age_ms=0,
                                          resolved=1 if enabled else None,
                                          current=set(self.refs), seen=set(self.refs)))
            self.npc.weapon_item_id = 43103
            self.effects = []
            if conflicting:
                self.decode.return_value = self.other
            # A visual 29 is ambiguous and must not extend either condition.
            self.queue.append((ORIGIN + 250, 40, A, 29, 0, 0.0))
            for self.ms in (501, 1001):
                self.wall = self.ms
                self.entry.update()
            latest = self.c.state()["profile_detail"]
            self.assertEqual(latest["current"], set())
            self.assertEqual(latest["seen"], set(self.refs))
            self.assertEqual(latest["resolved"], int(not conflicting) if enabled else None)
            self.assertEqual(detail["current"], set(self.refs))
            self.c.pool.submit(lambda: None).result(timeout=15)
            journal = self.c.journal.path.read_bytes()
            self.act("stop")
            self.assertIsNone(self.c.state()["profile_detail"])
            self.assertEqual(self.c.jobs[JOB], "submitted")
            self.act("atlas")
            self.entry.on_disable()
        self.host.Agent.GetNameByID.assert_not_called()
        self.assertTrue(self.host.Agent.GetEncNameByID.called)
        self.assertTrue(all(c == call(A) for c in self.host.Agent.GetEncNameByID.call_args_list))
        self.assertEqual(self.host.Effects.GetEffects.call_args_list, [call(A)] * 3)
        if not enabled:
            self.decode.assert_not_called()
        path, = (self.plan / "py4gw-reforged").glob("*.json")
        raw = path.read_bytes()
        digest = sha256(raw).hexdigest()
        manifest = json.loads(raw)
        self.assertEqual(manifest["version"], 4)
        segment, = manifest["segments"]
        blob = (path.parent / (segment + ".gws")).read_bytes()
        self.assertEqual(segment, sha256(blob).hexdigest())
        first, second, stable = json.loads(blob)["samples"]
        first_row, = first["changes"]
        self.assertEqual({k: first_row["state"][k] for k in self.refs}, self.refs)
        self.assertEqual(first_row["profile"]["name_ref"], 512)
        self.assertEqual(first_row["profile"]["weapon"], 188)
        self.assertEqual(first_row["profile"]["offhand"], 211)
        changed, = second["changes"]
        self.assertEqual(changed["profile"], {"weapon": 189})
        self.assertEqual(changed["state"], dict.fromkeys(self.refs))
        self.assertNotIn("changes", stable)
        page = (self.c.directory / "Atlas.html").read_text(encoding="utf-8")
        payload = json.loads(page.split('<script id="data" type="application/json">')[1].split("</script>")[0])
        self.assertEqual(payload["digests"], [digest])
        expected = {digest: {"512": self.label}} if enabled and not conflicting else None
        self.assertEqual(payload.pop("private_names", None), expected)
        self.assertEqual(page.count(self.label), int(expected is not None))
        self.assertNotIn(self.other, page)
        self.assertEqual(payload["condition_skills"], self.refs)
        self.assertEqual(set(payload["visual_hints"]["29"]), {"weakness", "cracked_armor"})
        visit, = payload["visits"]
        start, lost, same = visit["rich"]
        for field in self.refs:
            self.assertIs(start["entities"][0]["state"][field], True)
            self.assertIsNone(lost["entities"][0]["state"][field])
            self.assertIsNone(same["entities"][0]["state"][field])
        self.assertEqual(lost["entities"][0]["change"]["values"]["offhand"], 211)
        self.assertEqual(lost["entities"][0]["change"]["values"]["weapon"], 189)
        self.assertIsNone(same["entities"][0]["change"])
        event, = lost["window"]["events"]
        self.assertEqual((event["code"], event["value"]), (40, 29))
        result = subprocess.run(["cargo", "run", "--quiet", "--offline", "--locked", "--",
                                 "visit", str(path)], cwd=ROOT, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"3 samples | 3 observations", result.stdout)
        files = [journal, output.getvalue().encode(), result.stdout, result.stderr,
                 json.dumps(payload, ensure_ascii=False).encode()]
        for directory in (self.plan, self.c.directory / "archive"):
            files.extend(f.read_bytes() for f in directory.rglob("*") if f.is_file())
        for data in files:
            for marker in ("PRIVATE", self.label, self.other, json.dumps(self.label)[1:-1]):
                self.assertNotIn(marker.encode(), data)
        for secret in (A, B, 43101, 43102, 43103, 620018):
            self.assertNotRegex(blob, rb"(?<![\da-f])" + str(secret).encode() + rb"(?![\da-f])")

    def test_private_label_with_six_conditions_and_hand_swap(self):
        self.run_visit(True)

    def test_disabled_label_never_decoded(self):
        self.run_visit(False)

    def test_conflicting_private_label_hidden_for_whole_visit(self):
        self.run_visit(True, conflicting=True)
