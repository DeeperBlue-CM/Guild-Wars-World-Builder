"""SYN-CONDITIONS-G-v1. Materialized doubles only, no Py4GW imports."""

import json
from pathlib import Path
import sys
from types import SimpleNamespace as Record
import unittest
from unittest.mock import Mock, call

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/py4gw/WorldBuilder"))
from gwwb_world.agent_events import event_window
from gwwb_world.delta import Delta
from gwwb_world.profiles import INDIRECT, ProfileBook
from gwwb_world.reforged_conditions import (
    CONDITION_SKILLS, VISUALS, ReforgedConditions, visual_signals,
)

CATALOG = {
    "Blind": 479, "Burning": 480, "Disease": 483,
    "Dazed": 485, "Weakness": 486, "Cracked_Armor": 2077,
}
AGENT = 620011


class ConditionsTests(unittest.TestCase):
    def setUp(self):
        self.ids = CATALOG.copy()
        self.skill = Record(GetID=Mock(side_effect=self.ids.get))
        self.effects = Record(GetEffects=Mock(return_value=[]))
        self.living = Record(agent_id=AGENT, login_number=0, allegiance=1, name="PRIVATE",
                             is_burning=True, is_conditioned=True)
        self.source = ReforgedConditions(self.effects, self.skill)

    def observe(self):
        return self.source.observe(AGENT, self.living)

    def check(self, row, *fields):
        self.assertEqual(set(row), set(INDIRECT) | {"effects_covered"})
        self.assertIs(row["effects_covered"], bool(fields))
        for field in INDIRECT:
            self.assertIs(row[field], True if field in fields else None)
        for marker in ("PRIVATE", str(AGENT), "620013", "620014"):
            self.assertNotIn(marker, json.dumps(row))

    def test_six_exact_skill_ids_from_one_party_read(self):
        self.assertEqual(CONDITION_SKILLS,
                         dict(blindness=479, burning=480, disease=483, dazed=485,
                              weakness=486, cracked_armor=2077))
        self.skill.GetID.assert_not_called()
        self.effects.GetEffects.assert_not_called()
        self.effects.GetEffects.return_value = [
            Record(skill_id=i, agent_id=620013, effect_id=620014, name="PRIVATE")
            for i in [479, 480, 483, 485, 486, 2077, 2077]]
        self.check(self.observe(), *INDIRECT)
        self.skill.GetID.assert_has_calls([call(name) for name in CATALOG], any_order=True)
        self.assertEqual(self.skill.GetID.call_count, 6)
        self.effects.GetEffects.assert_called_once_with(AGENT)
        self.effects.GetEffects.return_value = []
        self.check(self.observe())
        self.assertEqual(self.skill.GetID.call_count, 6)
        self.assertEqual(self.effects.GetEffects.call_count, 2)

    def test_incomplete_or_different_host_catalogue_and_visit_reset(self):
        self.ids.update(Blind=223, Burning=480.0, Disease=True, Dazed=0)
        del self.ids["Cracked_Armor"]
        self.effects.GetEffects.return_value = [Record(skill_id=i) for i in CATALOG.values()]
        self.check(self.observe(), "weakness")
        self.ids.update(CATALOG)
        self.source.begin()
        self.check(self.observe(), *INDIRECT)
        self.skill.GetID.side_effect = lambda name: self.ids[name]
        del self.ids["Weakness"]
        self.source.begin()
        self.check(self.observe(), "blindness", "burning", "dazed", "disease", "cracked_armor")

    def test_namespaces_caster_and_visual_clues_do_not_set_state(self):
        self.living.visible_effects = [Record(id=i, has_ended=0) for i in (24, 25, 26, 28, 29)]
        self.effects.GetEffects.return_value = [
            Record(skill_id=i, agent_id=480, effect_id=479)
            for i in (24, 25, 26, 28, 29, 223, 224, 227, 229, 230, 478, 823, 2082)]
        self.check(self.observe())
        self.assertEqual(self.source.visual_signals(self.living), (24, 25, 26, 28, 29))
        self.assertEqual(VISUALS[29], ("weakness", "cracked_armor"))
        for skill, field in ((486, "weakness"), (2077, "cracked_armor")):
            self.effects.GetEffects.return_value = [Record(skill_id=skill)]
            self.check(self.observe(), field)

    def test_optional_modules_or_failed_api_never_become_false(self):
        for source in (ReforgedConditions(), ReforgedConditions(self.effects),
                       ReforgedConditions(skill=self.skill)):
            self.check(source.observe(AGENT, self.living))
        self.effects.GetEffects.assert_not_called()
        self.effects.GetEffects.side_effect = RuntimeError("PRIVATE")
        self.check(self.observe())
        self.effects.GetEffects.side_effect = None
        self.effects.GetEffects.return_value = [Record(skill_id=480)]
        self.check(self.observe(), "burning")
        self.skill.GetID.side_effect = RuntimeError("PRIVATE")
        self.source.begin()
        self.check(self.observe())

    def test_incomplete_or_malformed_snapshots_discard_the_batch(self):
        for value in (None, {}, "PRIVATE", (item for item in ()), [Record()],
                      [Record(skill_id=480), Record(skill_id=True)],
                      [Record(skill_id=480.0)], [Record(skill_id="480")],
                      [Record(skill_id=0)], [Record(skill_id=2**32)]):
            self.effects.GetEffects.return_value = value
            self.check(self.observe())

    def test_no_player_or_wrong_identity_lookup_and_mid_read_changes(self):
        for identity in (None, 0, False, 2**32, AGENT + 1):
            self.check(self.source.observe(identity, self.living))
        for changes in (dict(login_number=5), dict(login_number=False), dict(is_player=True),
                        dict(is_npc=False), dict(agent_id=AGENT + 1), dict(agent_id=float(AGENT))):
            self.check(self.source.observe(AGENT, Record(**(vars(self.living) | changes))))
        self.effects.GetEffects.assert_not_called()
        self.skill.GetID.assert_not_called()

        def changed(identity):
            self.living.login_number = 5
            return [Record(skill_id=480)]

        self.effects.GetEffects.side_effect = changed
        self.check(self.observe())

    def test_visual_snapshot_discards_ended_signals_and_never_walks_native_property(self):
        class Native:
            _fields_ = []
            login_number = 0
            accessed = False

            @property
            def visible_effects(self):
                self.accessed = True
                return []

        native = Native()
        self.assertIsNone(visual_signals(native))
        self.assertFalse(native.accessed)
        self.living.visible_effects = [
            Record(id=24, has_ended=0), Record(id=25, has_ended=1),
            Record(id=24, has_ended=0), Record(id=99, has_ended=0),
        ]
        self.assertEqual(visual_signals(self.living), (24,))
        self.living.visible_effects.append(Record(id=28, has_ended=None))
        self.assertIsNone(visual_signals(self.living))
        self.living.visible_effects = []
        self.assertEqual(visual_signals(self.living), ())
        self.living.login_number = 7
        self.assertIsNone(visual_signals(self.living))

    def test_observed_then_unknown_at_profile_boundary(self):
        book = ProfileBook()
        states = []
        for tick, skills in enumerate(([480], [], [2077])):
            self.effects.GetEffects.return_value = [Record(skill_id=s) for s in skills]
            row = dict(native=AGENT, npc=True, login=0, model=17, x=2, y=4, **self.observe())
            sample = book.observe(tick * 500, [row], lambda key: {})
            states.append(sample["entities"][0]["state"])
        self.assertEqual([x["burning"] for x in states], [True, None, None])
        self.assertEqual([x["cracked_armor"] for x in states], [None, None, True])

    def test_exact_replay_after_no_change_then_loss_of_evidence(self):
        source = "py4gw-reforged"
        book, writer, reader = ProfileBook(), Delta(source), Delta(source)
        encoded = []
        for tick, skills in enumerate((CATALOG.values(), CATALOG.values(), [])):
            self.effects.GetEffects.return_value = [Record(skill_id=s) for s in skills]
            row = dict(native=AGENT, npc=True, login=0, model=17, x=2, y=4, **self.observe())
            sample = book.observe(tick * 500, [row], lambda key: {})
            sample.update(window=event_window([], {}), interactions=[], quests=[])
            raw = json.dumps(writer.encode(sample))
            self.assertNotIn(str(AGENT), raw)
            encoded.append(json.loads(raw))
            self.assertEqual(reader.decode(json.loads(raw)), sample)
        first, stable, lost = encoded
        self.assertEqual(first["changes"][0]["state"], dict(CONDITION_SKILLS, x=2, y=4))
        self.assertEqual(stable, {"t_ms": 500})
        self.assertEqual(lost["changes"][0]["state"], dict.fromkeys(INDIRECT))
        for wrong in (True, False, 25, 224, 479, 480.0, "480"):
            first["changes"][0]["state"]["burning"] = wrong
            with self.assertRaises(ValueError):
                Delta(source).decode(first)
