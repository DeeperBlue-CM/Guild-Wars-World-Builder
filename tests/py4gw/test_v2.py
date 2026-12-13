"""SYN-VISIT-02-v2. All host calls use local test doubles."""

import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from test_view import FakeUI
from test_widget import fake_library, settle

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"))
from gwwb_world import create
from gwwb_world.provider import Reforged, Synthetic
from gwwb_world.segments import inspect_visit
from gwwb_world.visit import decode_visit, encode_visit, enrich_dialogues, validate_visit

DIALOGUE = (12, "dialogue", 1, 1)
ENEMY = (12, "enemy", 1, 1)
HOST = "py4gw-reforged"
CATALOG = [dict(id=9, text="Le passage est ouvert.", choices=[
    dict(id=17, text="Entrer"), dict(id=88, text="Choix non observé")])]


def fixture():
    provider = Synthetic()
    quests, dialog = provider.context("dialogue")
    return dict(t_ms=0, observations=provider.sample("dialogue"), quests=quests, dialogue=dialog)


class VisitV2Tests(unittest.TestCase):
    def test_round_trip_selection_and_unknowns(self):
        first = fixture()
        first["dialogue"]["selected"] = 12
        first["quests"] = [dict(id=n, state=s) for n, s in enumerate(
            ("active", "completed", "absent", "unknown"), start=1)]
        second = dict(t_ms=0, observations=[], quests=None, dialogue=None)
        data = encode_visit(DIALOGUE, "synthetic", 0, [first, second])
        record = validate_visit(data, DIALOGUE, "synthetic")
        self.assertEqual(record["version"], 2)
        self.assertEqual(record["samples"], [first, second])
        self.assertEqual(encode_visit(DIALOGUE, "synthetic", 0, record["samples"]), data)
        self.assertEqual(decode_visit(data), record)
        with self.assertRaises(ValueError):
            decode_visit(data.replace(b'"version":2', b'"version":1'))

    def test_required_keys_and_versions(self):
        row = fixture()
        old = dict(t_ms=0, observations=row["observations"])
        for samples in ([old, row], [row, old], [dict(old, quests=None)], [dict(old, dialogue=None)]):
            with self.assertRaises(ValueError):
                encode_visit(DIALOGUE, "synthetic", 0, samples)
        original = decode_visit(encode_visit(DIALOGUE, "synthetic", 0, [old]))
        self.assertEqual(original["version"], 1)
        self.assertEqual(enrich_dialogues(original, CATALOG), original)
        with self.assertRaises(ValueError):
            encode_visit(ENEMY, "synthetic", 0, [dict(t_ms=0, observations=Synthetic().sample("enemy"))])

    def test_rejects_mismatched_dialogue_unoffered_choices_and_untrusted_text(self):
        row = fixture()
        dialog = row["dialogue"]
        for change in (dict(id=99), dict(id=True), dict(choices=None), dict(selected=11),
                       dict(selected=True), dict(selected=12.0), dict(selected=2**64),
                       dict(choices=dialog["choices"] * 2), dict(choices=[dict(id=1)]),
                       dict(choices=[dict(id=0, text=None)]), dict(text=" "),
                       dict(text="a" * 4097), dict(text="x\n"), dict(text="\udfff"),
                       dict(choices=[dict(id=3, text=None, data="FAKE_PRIVATE")])):
            with self.assertRaises(ValueError) as error:
                encode_visit(DIALOGUE, "synthetic", 0, [dict(row, dialogue=dict(dialog, **change))])
            self.assertNotIn("FAKE_PRIVATE", str(error.exception))
        for change in ({}, dict(text=None), dict(choices=[])):
            with self.assertRaises(ValueError):
                encode_visit(DIALOGUE, HOST, 0, [dict(row, dialogue=dict(dialog, **change))])

    def test_strict_quest_ids_and_states(self):
        q = dict(id=9, state="unknown")
        for quests in ({}, [q, q], [dict(q, state="private")], [dict(q, id=False)],
                       [dict(q, id=0)], [dict(q, id=2**64)], [dict(q, chat="FAKE_PRIVATE")]):
            with self.assertRaises(ValueError):
                encode_visit(DIALOGUE, "synthetic", 0, [dict(fixture(), quests=quests)])


class RecorderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.team = self.home / "board"
        self.team.mkdir()
        plan = dict(version=1, jobs=[dict(map_id=m, category=c, context=k, slot=s)
                                    for m, c, k, s in (DIALOGUE, ENEMY)])
        (self.team / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        self.host = h = fake_library()
        h.AgentArray.GetEnemyArray = lambda: [40501, 40502]
        # Both candidates belong to the enemy list. Exclude the second by login.
        h.Agent.GetLivingAgentByID = lambda i: NS(allegiance=3, login_number=0 if i == 40501 else 555)
        h.Dialog.get_active_dialog_buttons = lambda: [
            NS(dialog_id=17, message="FAKE_PRIVATE"), NS(dialog_id=17), NS(dialog_id=0), NS(dialog_id=18)]
        h.Quest = NS(GetActiveQuest=Mock(return_value=4),
                     IsQuestCompleted=Mock(side_effect=lambda i: i == 5))
        patched = patch.dict(sys.modules, {"Py4GWCoreLib": h})
        patched.start()
        self.addCleanup(patched.stop)

    def start(self, **options):
        settings = dict(source=HOST, team_folder=str(self.team), **options)
        (self.home / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        app = create(self.home)
        self.addCleanup(app.controller.close)
        app.controller.clock = lambda: 10.0
        settle(app)
        return app

    def deposit(self, app, job):
        for action in ("claim", "start", "stop"):
            app.controller.command(action, job if action != "stop" else None)
            settle(app)
        self.assertEqual(app.snapshot["jobs"][job], "submitted")
        data = (self.team / HOST / ("-".join(map(str, job)) + ".json")).read_bytes()
        if job == ENEMY:
            visit = inspect_visit(data, self.team / HOST, job, HOST, collect=True)
            self.assertEqual(visit["version"], 4)
            data += b"".join((self.team / HOST / (key + ".gws")).read_bytes() for key in visit["segments"])
        for secret in (b"FAKE_PRIVATE", b"40501", b"40502", b"778899", b"Entrer"):
            self.assertNotIn(secret, data)
        if job == ENEMY:
            return visit
        return validate_visit(data, job, HOST)

    def test_quest_opt_in_enemy_players_filtered_and_unavailable_context(self):
        app = self.start()
        row = self.deposit(app, ENEMY)["samples"][0]
        self.assertEqual(len(row["observations"]), 1)
        self.assertIsNone(row["quests"])
        self.assertIsNone(row["dialogue"])
        self.host.Quest.GetActiveQuest.assert_not_called()
        self.host.Quest.IsQuestCompleted.assert_not_called()
        fake = Synthetic()
        self.assertNotEqual(fake.sample("enemy"), fake.sample("enemy"))

    def test_dialogue_choices_quest_scope_and_catalog_only_on_display_copy(self):
        app = self.start(quest_ids=[4, 5, 6], dialogue_catalog=CATALOG)
        raw = self.deposit(app, DIALOGUE)
        row = raw["samples"][0]
        self.assertEqual(row["quests"], [dict(id=4, state="active"), dict(id=5, state="completed"),
                                         dict(id=6, state="unknown")])
        self.assertEqual([c.args[0] for c in self.host.Quest.IsQuestCompleted.call_args_list], [4, 5, 6])
        self.assertEqual(row["dialogue"], dict(id=9, text=None, selected=None,
                                              choices=[dict(id=17, text=None), dict(id=18, text=None)]))
        display = enrich_dialogues(raw, CATALOG)
        node = display["samples"][0]["dialogue"]
        self.assertEqual(node["text"], CATALOG[0]["text"])
        self.assertEqual(node["choices"], [dict(id=17, text="Entrer"), dict(id=18, text=None)])
        self.assertIsNone(row["dialogue"]["text"])
        self.assertIsNone(node["selected"])
        with self.assertRaises(ValueError):
            encode_visit(DIALOGUE, HOST, 0, display["samples"])

    def test_changed_dialogue_and_failed_quest_reads_remain_unknown(self):
        h = self.host
        h.Quest.IsQuestCompleted.side_effect = RuntimeError("FAKE_PRIVATE")
        h.Dialog.get_active_dialog = Mock(side_effect=[
            NS(dialog_id_authoritative=True, dialog_id=9, agent_id=40501),
            NS(dialog_id_authoritative=True, dialog_id=10, agent_id=40501)])
        reader = Reforged(h.Map, h.AgentArray, h.Agent, h.Dialog, h.Quest, [4])
        self.assertEqual(reader.sample("dialogue")[0]["dialogue_ref"], 9)
        self.assertEqual(reader.context("dialogue"), ([dict(id=4, state="unknown")], None))

    def test_invalid_settings_fail_before_host_sampling(self):
        for options in (dict(quest_ids=[True]), dict(quest_ids=[1, 1]), dict(quest_ids="1"),
                        dict(dialogue_catalog=CATALOG * 2), dict(unknown=1),
                        dict(dialogue_catalog=[dict(CATALOG[0], selected=17)])):
            with self.assertRaises(ValueError):
                self.start(**options)
        self.host.Quest.GetActiveQuest.assert_not_called()

    def test_atlas_action_and_failure_are_independent_of_capture(self):
        app = self.start(dialogue_catalog=CATALOG)
        ui = FakeUI(click="atlas")
        ui.set_next_window_size = lambda *args: None
        app.draw(ui)
        self.assertNotIn("atlas", ui.buttons)
        self.deposit(app, ENEMY)
        builder = Mock()
        with patch.dict(sys.modules, {"gwwb_world.atlas": NS(build_board=builder)}):
            app.draw(ui)
            self.assertIn("atlas", ui.buttons)
            self.assertIn("Ennemis non joueurs", " ".join(ui.lines))
            app.update()
            settle(app)
            builder.assert_called_once_with(self.team, HOST, app.controller.directory / "Atlas.html", CATALOG, maps=None)
            self.assertIn("Atlas.html", app.snapshot["message"])
            self.assertNotIn(str(self.home), app.snapshot["message"])
            builder.side_effect = OSError("FAKE_PRIVATE")
            app.controller.command("atlas")
            settle(app)
            self.assertTrue(app.snapshot["error"])
            self.assertNotIn("FAKE_PRIVATE", app.snapshot["message"])
            self.assertEqual(app.snapshot["jobs"][ENEMY], "submitted")
