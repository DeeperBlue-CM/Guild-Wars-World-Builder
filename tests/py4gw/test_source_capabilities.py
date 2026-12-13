"""SYN-SOURCE-D. Availability, saturation and stale host frames, using only doubles."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace as Record
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/py4gw/WorldBuilder"))
from gwwb_world.provider import Reforged, Synthetic


class SourceCapabilities(unittest.TestCase):
    def setUp(self):
        self.ids = [61267, 61268, 61269]
        self.dialogue = Record(agent_id=61267, dialog_id=0, context_dialog_id=44,
                               dialog_id_authoritative=False, text="PRIVATE")
        self.arrays = Record(GetNPCMinipetArray=lambda: self.ids)
        # 61268 is a player. 61269 represents an ambiguous miniature.
        self.agents = Record(
            GetAgentByID=lambda i: Record(is_living_type=True, pos=Record(x=1, y=0)),
            GetLivingAgentByID=lambda i: Record(login_number=98765 if i == 61268 else 0),
            GetModelID=lambda i: 0 if i == 61269 else 12,
        )
        self.reader = Reforged(None, self.arrays, self.agents,
                               Record(get_active_dialog=lambda: self.dialogue))

    def test_capacity_before_category_and_player_filters(self):
        for count in (299, 300, 301):
            self.reader.begin()
            # Simulate the shared producer capping its published list at 300.
            rows = self.reader.sample("npc", shared_count=min(count, 300))
            status = self.reader.capabilities()
            self.assertEqual(len(rows), 2)
            self.assertIsNone(rows[1]["model_id"])
            self.assertIn("minipet_ambiguous", status["risks"])
            self.assertEqual(status["capacity"], "unknown" if count < 300 else "possibly_full")
            self.assertIsNone(status["loss_count"])
            self.assertEqual(status["events"], "off")
            self.assertEqual(status["freshness"], "unknown")
            for marker in ("PRIVATE", "61267", "61268", "61269", "98765"):
                self.assertNotIn(marker, json.dumps([rows, status, self.reader.capability_warning]))
        self.reader.sample("npc")
        self.assertIn("capacity", self.reader.capabilities()["risks"])
        self.reader.begin()
        self.assertEqual(self.reader.capabilities()["risks"], [])
        self.ids = list(range(1, 301))
        self.reader.sample("npc")
        self.assertIn("capacity", self.reader.capabilities()["risks"])

    def test_stale_frame_breaks_continuity_and_never_uses_duplicate_data_as_a_clock(self):
        first = self.reader.sample("npc", frame_sequence=10)
        self.assertEqual(first, self.reader.sample("npc", frame_sequence=11))
        with self.assertRaises(ValueError):
            self.reader.sample("npc", frame_sequence=11)
        self.assertEqual(self.reader.capabilities()["freshness"], "stale")
        self.assertNotEqual(first, self.reader.sample("npc", frame_sequence=12))
        self.assertIn("gap", self.reader.capabilities()["risks"])

    def test_absence_empty_failure_unconfirmed_and_offered(self):
        self.ids = []
        self.assertEqual(self.reader.sample("npc"), [])
        self.assertEqual(self.reader.capabilities()["availability"], "empty")
        self.ids = None
        with self.assertRaises(ValueError):
            self.reader.sample("npc")
        self.assertEqual(self.reader.capabilities()["availability"], "unavailable")
        self.arrays.GetNPCMinipetArray = lambda: int("PRIVATE")
        with self.assertRaisesRegex(ValueError, "^Source unavailable$"):
            self.reader.sample("npc")
        self.assertNotIn("PRIVATE", self.reader.capability_warning)
        self.assertEqual(self.reader.sample("dialogue"), [])
        self.assertEqual(self.reader.capabilities()["dialogue"], "unconfirmed")
        self.assertIn("non confirmé", self.reader.capability_warning)
        self.dialogue.dialog_id = 11
        self.dialogue.dialog_id_authoritative = True
        self.reader.dialogs.get_active_dialog_buttons = lambda: [Record(dialog_id=8, message="PRIVATE")]
        self.reader.sample("dialogue")
        self.assertEqual(self.reader.capabilities()["dialogue"], "offered_only")
        self.assertIsNone(self.reader.context("dialogue")[1]["selected"])
        self.assertEqual(Synthetic().capability_warning, "")
