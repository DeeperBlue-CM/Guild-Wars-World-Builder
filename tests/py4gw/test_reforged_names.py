"""SYN-NAMES-G-01. Encoded references invented for the test. No live imports."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace as Record
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/py4gw/WorldBuilder"))
from gwwb_world.profiles import ProfileBook
from gwwb_world.reforged_names import name_ref, label
from gwwb_world.reforged_events import ReforgedEvents

KEY = 602113
TABLE = "Py4GWCoreLib.native_src.internals.string_table"


def encoded(*words):
    return [b for w in (*words, 0) for b in (w & 255, w >> 8)]


def npc(**changes):
    values = dict(agent_id=KEY, login_number=0, player_number=112, agent_model_type=0x2000,
                  is_player=False, is_npc=True, allegiance=3, name="PRIVATE_ACTOR")
    return Record(**(values | changes))


class ReforgedNamesTests(unittest.TestCase):
    def setUp(self):
        self.person = npc()
        self.raw = Mock(return_value=encoded(0x0300))
        self.agents = Record(GetEncNameByID=self.raw, GetLivingAgentByID=Mock(return_value=self.person),
                             GetNameByID=Mock(side_effect=AssertionError))
        self.segment = Mock(return_value="Éclaireur fictif")
        self.table = Record(_decode_codepoints_segment=self.segment, decode=Mock(side_effect=AssertionError))
        modules = patch.dict(sys.modules, {TABLE: self.table})
        modules.start()
        self.addCleanup(modules.stop)

    def tearDown(self):
        self.agents.GetNameByID.assert_not_called()
        self.table.decode.assert_not_called()

    def ref(self):
        return name_ref(self.agents, KEY, self.person)

    def preview(self, ref=512):
        return label(self.agents, KEY, self.person, ref)

    def test_numeric_only_and_optional_label(self):
        self.assertEqual(self.ref(), 512)
        self.segment.assert_not_called()
        self.assertEqual(self.preview(), "Éclaireur fictif")
        self.segment.assert_called_once_with((0x0300,))
        self.assertEqual(self.raw.call_count, 3)

    def test_index_with_continuation_and_optional_parameter(self):
        # Base 0x7f00, high digit 2, low digit 0x0234.
        for suffix in [(), (0x8101, 0x0135), (0x8100, 0x8101, 0x9001, 0x0300)]:
            words = (0x8102, 0x0334, *suffix)
            self.raw.return_value = bytes(encoded(*words))
            self.assertEqual(self.ref(), 65588)
            self.assertEqual(self.preview(65588), "Éclaireur fictif")
            self.segment.assert_called_with(words)

    def test_incomplete_literal_wrapped_or_ambiguous_names_rejected(self):
        for raw in [None, [], [0, 3], [0, 3, 0], [False, 3, 0, 0], [256, 2, 0, 0],
                    [0, 3, 0, 0, 0, 0], "PRIVATE", encoded(0x100), encoded(0x8102),
                    encoded(0x0ba9), encoded(0x0ba9, 0x010a, 0x41, 1),
                    encoded(0x010a), encoded(0x0300, 0x010a, 0x0353, 1),
                    encoded(0x0300, 2, 0x0353), encoded(0x0300, 0x0353),
                    encoded(0x0300, 0x8101), encoded(0x0300, 0x8101, 0x0240, 0x0241),
                    encoded(0xffff, 0xffff, 0x7000), encoded(0x300, *[0xffff]*4, 0x7000),
                    encoded(*[0x8100]*9, 0x300)]:
            with self.subTest(raw=raw):
                self.raw.return_value = raw
                self.assertIsNone(self.ref())
                self.assertIsNone(self.preview())
        self.segment.assert_not_called()

    def test_players_missing_and_recycled_id_rejected_before_fetch(self):
        for person in (None, Record(), npc(login_number=42), npc(login_number=False),
                       npc(agent_id=KEY+1), npc(is_npc=False), npc(is_player=True),
                       npc(agent_model_type=0x3000), npc(player_number=0), npc(allegiance=4),
                       npc(allegiance=True), npc(allegiance=5), npc(player_number=222)):
            with self.subTest(person=person):
                self.agents.GetLivingAgentByID.return_value = person
                self.assertIsNone(self.ref())
                self.assertIsNone(self.preview())
        self.raw.assert_not_called()
        self.segment.assert_not_called()

    def test_identity_change_during_numeric_read(self):
        def replace(key):
            self.person.login_number = 22
            return encoded(0x300)
        self.raw.side_effect = replace
        self.assertIsNone(self.ref())
        self.segment.assert_not_called()

    def test_label_requires_identical_raw_and_identity_around_decode(self):
        for wrong in (True, 512.0, None, 513):
            self.assertIsNone(self.preview(wrong))
        self.segment.assert_not_called()
        self.raw.side_effect = [encoded(0x300), encoded(0x300, 0x8101, 0x0240)]
        self.assertIsNone(self.preview())
        self.raw.side_effect = None

        def replace(words):
            self.person.player_number += 1
            return "PRIVATE"
        self.segment.side_effect = replace
        self.assertIsNone(self.preview())

    def test_deferred_or_incompatible_display_never_changes_reference(self):
        for module in (None, Record(), Record(_string_table_loaded=False,
                                              _decode_codepoints_segment=self.segment)):
            with patch.dict(sys.modules, {TABLE: module}):
                self.assertEqual(self.ref(), 512)
                self.assertIsNone(self.preview())
        self.segment.assert_not_called()
        for result in ("", " ", " Too", "A"*97, "A\nB", "A\u202eB", "A\x00B", "X##B",
                       "%str1%", "A<num>", "A[key]", "{0}", 512):
            self.segment.return_value = result
            self.assertIsNone(self.preview())
        self.segment.side_effect = RuntimeError("PRIVATE")
        self.assertIsNone(self.preview())
        self.assertEqual(self.ref(), 512)
        self.raw.side_effect = OSError("PRIVATE")
        self.assertIsNone(self.ref())
        self.assertIsNone(self.preview())

    def test_slow_profile_revision_and_offline_delta_replay(self):
        from gwwb_world.delta import Delta
        book, source = ProfileBook(), ReforgedEvents()
        row = dict(npc=True, native=KEY, login=0, model=112, allegiance=3, x=1, y=2)
        writer, reader = Delta("py4gw-reforged"), Delta("py4gw-reforged")
        names = []
        for t in (0, 500, 30000):
            if t:
                self.raw.return_value = encoded(0x0301)
            previous = book.last_ms
            frame = book.observe(t, [row], lambda key: dict(name_ref=self.ref()))
            frame.update(interactions=[], quests=[], window=source.capture(previous, t, {}))
            raw = json.dumps(writer.encode(frame))
            self.assertNotIn(str(KEY), raw)
            self.assertNotIn("PRIVATE", raw)
            restored = reader.decode(json.loads(raw))
            self.assertEqual(restored, frame)
            change = restored["entities"][0]["change"]
            names.append(change and change["values"]["name_ref"])
        self.assertEqual(names, [512, None, 513])
        self.assertEqual(self.raw.call_count, 2)
        self.segment.assert_not_called()

    def test_local_label_opt_in_conflicts_and_session_boundary(self):
        from gwwb_world.rich_reforged import RichReforged
        arrays = Record(GetEnemyArray=lambda: [KEY])
        self.agents.GetAgentByID = lambda key: Record(agent_id=key, is_living_type=True,
                                                     pos=Record(x=1, y=2, zplane=0))
        source = RichReforged(None, arrays, self.agents, None)
        first = source.capture("enemy", 0)
        self.assertEqual(first["entities"][0]["change"]["values"]["name_ref"], 512)
        self.assertEqual(source.local_labels(), {})
        self.segment.assert_not_called()
        source = RichReforged(None, arrays, self.agents, None, local_names=True)
        self.assertEqual(source.capture("enemy", 0), first)
        self.assertEqual(source.local_labels(), {512: "Éclaireur fictif"})
        self.segment.return_value = "Autre libellé"
        row, = source.capture("enemy", 30000)["entities"]
        self.assertIsNone(row["change"])
        self.assertEqual(source.local_labels(), {})
        source.begin()
        self.assertEqual(source.local_labels(), {})
        self.assertEqual(source.capture("enemy", 0), first)
        self.assertEqual(source.local_labels(), {512: "Autre libellé"})
        source.begin()
        self.assertEqual(source.local_labels(), {})
