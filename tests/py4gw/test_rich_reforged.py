"""SYN-REFORGED-F-v1. Strict in-memory doubles, no Py4GW host required."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace as Record
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/py4gw/WorldBuilder"))
from gwwb_world.delta import Delta
from gwwb_world.profiles import INDIRECT
from gwwb_world.reforged_events import EventBatch, ReforgedEvents
from gwwb_world.rich_reforged import RichReforged

A, B = 620011, 620015
SOURCE = "py4gw-reforged"


def living(key, allegiance=3, **overrides):
    record = Record(agent_id=key, login_number=0, agent_model_type=0x2000, player_number=112,
                    allegiance=allegiance, is_npc=True, is_player=False, primary=7, secondary=3,
                    weapon_type=1, level=19, hp=0.8, energy=0, max_hp=200, max_energy=35,
                    hp_pips=-0.5, energy_regen=2, is_deep_wounded=True, is_bleeding=False,
                    is_weapon_spelled=True, is_knocked_down=False, is_casting=True, skill=81,
                    is_attacking=False, is_moving=True, is_dead=False, is_burning=True,
                    name="PRIVATE", weapon_item_id=620016, owner=620017)
    vars(record).update(overrides)
    return record


def base(key):
    return Record(agent_id=key, pos=Record(x=1.5, y=-2, zplane=0), z=0,
                  is_living_type=True, rotation_angle=-0.5, velocity=Record(x=0.2, y=0.3))


def dialogue(key, context=71, authoritative=False):
    return Record(agent_id=key, context_dialog_id=context, dialog_id=75,
                  dialog_id_authoritative=authoritative, message="PRIVATE")


class RichReforgedTests(unittest.TestCase):
    def setUp(self):
        self.people = {A: living(A), B: living(B, owner=A)}
        self.bases = {key: base(key) for key in self.people}
        self.arrays = Record(GetEnemyArray=lambda: list(self.people), GetNPCMinipetArray=lambda: [])
        self.agents = Record(GetAgentByID=self.bases.get, GetLivingAgentByID=self.people.get,
                             GetNameByID=Mock(side_effect=AssertionError))
        self.buttons = [Record(dialog_id=8, native=Record(dialog_id=8, message="PRIVATE")),
                        Record(dialog_id=9, native=None, message="PRIVATE"),
                        Record(dialog_id=8, native=None), Record(dialog_id=True)]
        self.dialogs = Record(get_active_dialog=Mock(return_value=None),
                              get_active_dialog_buttons=lambda: self.buttons)
        self.source = RichReforged(None, self.arrays, self.agents, self.dialogs)

    def test_numeric_profiles_tristate_and_slow_rechecks(self):
        items = [Record(model_file_id=i) for i in range(10, 19)]
        union = Record(items=items, weapon=items[0], chest=items[0])
        self.people[A].equipment = Record(items_union=union)
        self.people[B].energy = float("nan")
        self.people[B].is_dead = 0
        self.people[B].is_casting = False
        frame = self.source.capture("enemy", 0)
        first, second = frame["entities"]
        self.assertEqual((first["model"], first["local_id"]), (112, 1))
        profile = first["change"]["values"]
        self.assertEqual(profile, dict(name_ref=None, primary=7, secondary=3, level=19,
                                      weapon=10, offhand=11, chest=12, legs=13, head=14,
                                      feet=15, hands=16, costume_body=17, costume_head=18))
        self.assertIsNone(second["change"]["values"]["weapon"])
        state = first["state"]
        self.assertEqual((state["x"], state["y"], state["plane"], state["z"]), (1.5, -2, 0, 0))
        self.assertEqual((state["orientation"], state["vx"], state["vy"]), (-0.5, 0.2, 0.3))
        self.assertEqual((state["hp"], state["hp_regen"], state["energy"]), (0.8, -0.5, 0))
        self.assertEqual(state["casting_skill"], 81)
        self.assertIsNone(state["owner"])
        self.assertEqual(second["state"]["owner"], 1)
        for k in ("casting_skill", "energy", "dead"):
            self.assertIsNone(second["state"][k])
        self.assertIs(state["bleeding"], False)
        self.assertIs(state["deep_wound"], True)
        self.assertIs(state["weapon_spell"], True)
        for field in INDIRECT:
            self.assertIsNone(state[field])
        self.agents.GetNameByID.assert_not_called()
        for marker in ("PRIVATE", "62001", "login_number", "weapon_item_id"):
            self.assertNotIn(marker, json.dumps(frame))
        items[2].model_file_id = 90
        self.people[A].is_bleeding = True
        later = self.source.capture("enemy", 500)["entities"][0]
        self.assertIsNone(later["change"])
        self.assertIs(later["state"]["bleeding"], True)
        self.people[A].weapon_type = 2
        updated = self.source.capture("enemy", 1000)["entities"][0]
        self.assertEqual(updated["revision"], 2)
        self.assertEqual(updated["change"]["values"]["chest"], 90)
        self.assertEqual(updated["change"]["previous_check_ms"], 0)
        self.people[A].equipment = None
        self.assertIsNone(self.source.capture("enemy", 31_000)["entities"][0]["change"]["values"]["chest"])

    def test_live_layout_is_not_evaluated_and_actions_wait_for_visit(self):
        class PackedLiving(Record):
            _fields_ = ()
            touched = False

            @property
            def equipment(self):
                self.touched = True
                raise RuntimeError("PRIVATE")

        self.people[A] = PackedLiving(**vars(living(A)))
        clock = Record(get_tick_count64=Mock(return_value=1000))
        events = ReforgedEvents.from_host(None, clock)
        src = RichReforged(None, self.arrays, self.agents, self.dialogs, events=events)
        clock.get_tick_count64.assert_not_called()
        src.begin()
        clock.get_tick_count64.assert_called_once()
        frame = src.capture("enemy", 0)
        self.assertFalse(self.people[A].touched)
        profile = frame["entities"][0]["change"]["values"]
        self.assertIsNone(profile["weapon"])
        self.assertIsNone(profile["offhand"])
        self.assertEqual(profile["level"], 19)

    def test_screen_players_missing_records_invalid_coordinates_and_reused_ids(self):
        self.source.capture("enemy", 0)
        for i, overrides in enumerate((dict(login_number=1), dict(login_number=False),
                                       dict(login_number=None), dict(is_player=True), dict(is_npc=False),
                                       dict(agent_model_type=0x3000), dict(agent_id=B), dict(allegiance=6))):
            self.people[A] = living(A, **overrides)
            frame = self.source.capture("enemy", i + 1)
            only, = frame["entities"]
            self.assertEqual(only["local_id"], 2)
            self.assertIsNone(only["state"]["owner"])
        self.people[A] = None
        self.bases[B].pos.x = float("inf")
        self.assertFalse(self.source.capture("enemy", 9)["entities"])
        self.people[A] = living(A, player_number=0)
        self.agents.GetModelID = Mock(return_value=112)
        for i in (0, 1):
            only, = self.source.capture("enemy", 10+i)["entities"]
            self.assertEqual(only["local_id"], 3+i)
            self.assertIsNone(only["model"])
            self.assertEqual(only["revision"], 1)
        self.agents.GetModelID.assert_not_called()

    def test_identity_change_during_profile_discards_entire_frame(self):
        def change_subject(key):
            self.people[key].player_number = 77
            return [0, 3, 0, 0]

        self.agents.GetEncNameByID = change_subject
        try:
            with self.assertRaisesRegex(ValueError, "^Source unavailable$"):
                self.source.capture("enemy", 0)
        finally:
            del self.agents.GetEncNameByID
        self.assertIn("gap", self.source.capabilities()["risks"])
        self.people[A] = living(A)
        self.source.begin()
        self.assertEqual(self.source.capture("enemy", 0)["entities"][0]["local_id"], 1)

    def test_silent_npc_tracks_survive_opening_and_closing_a_dialogue(self):
        self.people[A] = living(A, 6)
        self.people[B] = living(B, 6, has_quest=True)
        self.arrays.GetNPCMinipetArray = lambda: [A, B]
        for key, allegiance in ((A+1, 1), (A+2, 2), (A+3, 1)):
            self.people[key] = living(key, allegiance, login_number=int(key == A+3))
            self.bases[key] = base(key)
        self.arrays.GetAllyArray = lambda: [A+1, A+3]
        self.arrays.GetNeutralArray = lambda: [A+2]
        frame = self.source.capture("npc", 0)
        self.assertEqual([e["state"]["allegiance"] for e in frame["entities"]], [6, 1, 2, 6])
        self.assertFalse(frame["interactions"])
        self.assertIn("Alliés 1 · Neutres 1 · PNJ ou miniatures 2", self.source.profile_summary)
        self.assertIn("minipet_ambiguous", self.source.capabilities()["risks"])
        self.assertIn("miniatures", self.source.capability_warning)
        self.dialogs.get_active_dialog.return_value = dialogue(A)
        frame = self.source.capture("npc", 500)
        self.assertEqual([e["local_id"] for e in frame["entities"]], [1, 2, 3, 4])
        self.assertEqual(frame["interactions"][0]["subject"], 1)
        self.dialogs.get_active_dialog.return_value = None
        self.people[B].has_quest = False
        last = self.source.capture("npc", 1000)
        self.assertEqual([e["local_id"] for e in last["entities"]], [1, 2, 3, 4])
        self.assertTrue(all(e["change"] is None for e in last["entities"]))
        self.assertFalse(last["interactions"])

    def test_silent_mixed_group_preserves_privacy_and_missing_list_uncertainty(self):
        self.people[A] = living(A, 6, has_quest=False, owner=B)
        self.arrays.GetNPCMinipetArray = lambda: [A, A, B]
        self.arrays.GetNeutralArray = lambda: []
        self.dialogs.get_active_dialog.side_effect = ValueError("PRIVATE")
        for i, overrides in enumerate((dict(login_number=1), dict(is_player=True),
                dict(is_npc=False), dict(agent_model_type=0x3000), dict(login_number=None),
                dict(login_number=False), dict(allegiance=3), dict(agent_id=A))):
            self.people[B] = living(B, **dict({"allegiance":6}, **overrides))
            frame = self.source.capture("npc", i * 500)
            entry, = frame["entities"]
            self.assertEqual(entry["local_id"], 1)
            self.assertIsNone(entry["state"]["owner"])
            self.assertIn("Alliés ? · Neutres 0 · PNJ ou miniatures 1", self.source.profile_summary)
            for value in ("PRIVATE", str(A), str(B)):
                self.assertNotIn(value, json.dumps(frame))
        self.source.begin()
        self.assertEqual(self.source.profile_summary, "")

    def test_opening_only_deduplicated_and_never_promoted_to_choice(self):
        self.dialogs.get_active_dialog.return_value = dialogue(A)
        frame = self.source.capture("enemy", 0)
        self.assertEqual(frame["interactions"], [dict(t_ms=0, instance=1, interaction=1, subject=1,
                         context=71, dialogue=None, offered=[8], inferred=[9], gadget=False)])
        self.assertNotIn("PRIVATE", json.dumps(frame))
        self.assertFalse(self.source.capture("enemy", 500)["interactions"])
        self.dialogs.get_active_dialog.return_value = dialogue(A, 0)
        self.assertFalse(self.source.capture("enemy", 1000)["interactions"])
        self.dialogs.get_active_dialog.return_value = dialogue(A, 0, True)
        opened, = self.source.capture("enemy", 1500)["interactions"]
        self.assertEqual((opened["interaction"], opened["dialogue"], opened["context"]), (2, 75, None))
        self.dialogs.get_active_dialog.side_effect = [dialogue(A), dialogue(B)]
        self.assertFalse(self.source.capture("enemy", 2000)["interactions"])
        self.people[B].login_number = 1
        self.dialogs.get_active_dialog.side_effect = None
        self.dialogs.get_active_dialog.return_value = dialogue(B)
        self.assertFalse(self.source.capture("enemy", 2500)["interactions"])
        self.dialogs.get_active_dialog.side_effect = RuntimeError("PRIVATE")
        self.assertFalse(self.source.capture("enemy", 3000)["interactions"])
        self.assertNotIn("PRIVATE", self.source.capability_warning)

    def test_quest_transitions_only_for_selected_ids(self):
        quests = Record(GetActiveQuest=Mock(return_value=4), IsQuestCompleted=Mock(return_value=False))
        src = RichReforged(None, self.arrays, self.agents, self.dialogs, quests, (4,))

        def changes(t):
            return src.capture("enemy", t)["quests"]

        self.assertEqual(changes(0), [dict(t_ms=0, quest=4, state="active")])
        self.assertEqual(changes(500), [])
        quests.GetActiveQuest.return_value = 5
        self.assertEqual(changes(1000), [dict(t_ms=1000, quest=4, state="unknown")])
        quests.IsQuestCompleted.return_value = True
        self.assertEqual(changes(1500), [dict(t_ms=1500, quest=4, state="completed")])
        quests.IsQuestCompleted.side_effect = RuntimeError("PRIVATE")
        self.assertEqual(changes(2000), [dict(t_ms=2000, quest=4, state="unknown")])
        src.begin()
        self.assertEqual(changes(0), [dict(t_ms=0, quest=4, state="unknown")])
        self.assertTrue(all(call.args == (4,) for call in quests.IsQuestCompleted.call_args_list))

    def test_real_contract_roundtrip_and_only_stable_endpoints(self):
        def supplied(previous, now):
            return EventBatch(10, [(now+10, 30, B, 0, A, -0.15), (now+10, 30, B, 0, A+1, -0.15)])

        src = RichReforged(None, self.arrays, self.agents, self.dialogs, events=ReforgedEvents(supplied))
        encoder, decoder = Delta(SOURCE), Delta(SOURCE)
        for t, model, expected in ((0, 112, 0), (500, 112, 1), (1000, 200, 0), (1500, 200, 1)):
            self.people[A].player_number = model
            frame = src.capture("enemy", t)
            self.assertEqual(len(frame["window"]["events"]), expected)
            self.assertEqual(decoder.decode(json.loads(json.dumps(encoder.encode(frame)))), frame)
        src.begin()
        self.assertEqual(src.capture("enemy", 0)["window"]["events"], [])

    def test_capacity_failure_interruption_and_reset(self):
        self.arrays.GetAgentArray = lambda: list(range(1, 301))
        self.source.capture("enemy", 0)
        self.assertIn("capacity", self.source.capabilities()["risks"])
        self.assertIn("saturée", self.source.capability_warning)
        self.arrays.GetEnemyArray = Mock(side_effect=RuntimeError("PRIVATE"))
        with self.assertRaisesRegex(ValueError, "^Source unavailable$"):
            self.source.capture("enemy", 500)
        self.assertIn("gap", self.source.capabilities()["risks"])
        self.assertNotIn("PRIVATE", self.source.capability_warning)
        self.arrays.GetEnemyArray = lambda: [A]
        with self.assertRaises(ValueError):
            self.source.capture("enemy", 1000)
        self.source.begin()
        self.assertEqual(self.source.capture("enemy", 0)["entities"][0]["local_id"], 1)
        for category, instant in (("enemy", 0), ("npc", 500), ("dialogue", 500), ("enemy", True)):
            with self.assertRaises(ValueError):
                self.source.capture(category, instant)
