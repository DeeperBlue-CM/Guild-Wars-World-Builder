"""SYN-DIALOGUES-D-v1. Context, choices and results have different evidence."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/py4gw/WorldBuilder"))
from gwwb_world.dialogue_evidence import Interactions, quest_state


class Evidence(unittest.TestCase):
    def test_context_is_not_a_dialogue_or_a_completed_choice(self):
        log = Interactions()
        head = log.begin(1, 3, context=22, dialog=42, offered=[6, 6, 8], inferred=[6, 9])
        self.assertIsNone(head["dialogue"])
        self.assertEqual((head["context"], head["offered"], head["inferred"]), (22, [6, 8], [9]))
        scope = (1, 3, head["interaction"], 9)
        self.assertIsNone(log.confirmed(*scope, 1))
        sent = log.sent(*scope)
        self.assertFalse(sent["offered_natively"])
        self.assertNotIn("response", sent)
        self.assertIsNone(log.confirmed(1, 3, head["interaction"], 6, 12))
        self.assertEqual(log.confirmed(*scope, 11)["response"], 11)
        self.assertIsNone(log.confirmed(*scope, 11))

    def test_transition_and_unanswered_gadget(self):
        log = Interactions()
        head = log.begin(1, 3, dialog=42, authoritative=True, offered=[7])
        self.assertEqual(head["dialogue"], 42)
        scope = (1, 3, head["interaction"], 7)
        self.assertTrue(log.sent(*scope)["offered_natively"])
        gadget = log.begin(2, 3, gadget=True)
        self.assertTrue(gadget["gadget"])
        self.assertNotIn("response", gadget)
        self.assertIsNone(log.confirmed(*scope, 42))
        self.assertIsNone(log.sent(2, 3, head["interaction"], 7))
        log.end()
        self.assertIsNone(log.sent(2, 3, gadget["interaction"], 1))
        with self.assertRaisesRegex(ValueError, "^Invalid synthetic evidence$"):
            log.begin(1, 1, offered=["PRIVATE"])

    def test_missing_quest_is_unknown(self):
        self.assertEqual(quest_state(5, 6, False), "unknown")
        self.assertEqual(quest_state(5, 5, None), "unknown")
        self.assertEqual(quest_state(5, 5, False), "active")
        self.assertEqual(quest_state(5, 6, True), "completed")
