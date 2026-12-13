"""SYN-EQUIPMENT-G-01. Synthetic declarations and item doubles only."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace as Record
import unittest
from unittest.mock import Mock, call

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/py4gw/WorldBuilder"))
from gwwb_world.profiles import ProfileBook
from gwwb_world.reforged_equipment import SLOTS, equipment_layout, equipment_models, equipment_signal


def npc(cls=Record):
    return cls(agent_id=7839, agent_model_type=0x2000, player_number=217, login_number=0,
               weapon_type=7, weapon_item_id=43101, weapon_item_type=27,
               offhand_item_id=43102, offhand_item_type=24)


def item(ref):
    return Record(item_id=ref, agent_item_id=ref, equipped=1,
                  item_type=Record(ToInt=lambda: 27 if ref == 43101 else 24),
                  model_file_id=188 if ref == 43101 else 211, model_id=612,
                  is_inventory_item=False, is_storage_item=False, is_offered_in_trade=False,
                  name="PRIVATE")


def packed(stride=16):
    """Mirror declaration metadata only. No host memory or ctypes instances."""
    def field(start, size):
        return Record(offset=start, size=size)
    entry = Record(model_file_id=field(0, 4), type=field(4, stride - 15),
                   dye=field(stride - 11, 3), value=field(stride - 8, 4),
                   interaction=field(stride - 4, 4))
    array = Record(_type_=entry, _length_=9)
    union = Record(_fields_=[("items", array)], items=field(0, stride * 9))
    layout = Record(_fields_=[("items_union", union)], items_union=field(36, stride * 9),
                    ids_union=field(36 + stride * 9, 36))

    class Living(Record):
        _fields_ = [("equipment_ptr_ptr", Record(_type_=Record(_type_=layout)))]
        equipment_ptr_ptr = field(252, 4)

        @property
        def equipment(self):
            return self.read_table()

    return Living


class EquipmentTests(unittest.TestCase):
    def setUp(self):
        self.api = Record(PyItem=Mock(side_effect=item))
        self.blank = dict.fromkeys(SLOTS)
        self.table = Record(items_union=Record(items=tuple(Record(model_file_id=i)
                                                         for i in range(10, 19)),
                                               chest=Record(model_file_id=91919)))

    def test_bad_packed_table_is_never_followed_but_both_models_can_resolve(self):
        living = npc(packed(19))
        living.read_table = Mock(side_effect=RuntimeError("PRIVATE"))
        self.assertEqual(equipment_layout(living), "incompatible")
        models = equipment_models(living, self.api)
        self.assertEqual(models, self.blank | {"weapon": 188, "offhand": 211})
        self.assertEqual(self.api.PyItem.call_args_list, [call(43101), call(43102)])
        living.read_table.assert_not_called()
        for token in ("PRIVATE", "43101", "43102", "612", "7839"):
            self.assertNotIn(token, json.dumps(models))

    def test_checked_layout_and_independent_snapshot_use_nine_indices(self):
        living = npc(packed())
        living.read_table = Mock(return_value=self.table)
        row = npc()
        row.equipment = self.table
        self.assertEqual(equipment_layout(living), "verified")
        living.read_table.assert_not_called()
        self.assertEqual(equipment_layout(row), "materialized")
        for subject in (living, row):
            self.assertEqual(equipment_models(subject, self.api),
                             dict(weapon=10, offhand=11, chest=12, legs=13, head=14,
                                  feet=15, hands=16, costume_body=17, costume_head=18))
        self.api.PyItem.assert_not_called()

    def test_partial_or_misaligned_declarations_never_touch_the_property(self):
        for change in ("type", "offset", "count", "field"):
            cls = packed()
            array = cls._fields_[0][1]._type_._type_._fields_[0][1]._fields_[0][1]
            if change == "type":
                array._type_.type.size = 4
            elif change == "offset":
                array._type_.model_file_id.offset = 1
            elif change == "count":
                array._length_ = 8
            else:
                cls._fields_ = ()
            living = npc(cls)
            living.read_table = Mock(side_effect=RuntimeError("PRIVATE"))
            self.assertEqual(equipment_layout(living), "incompatible")
            self.assertEqual(equipment_models(living), self.blank)
            living.read_table.assert_not_called()

    def test_missing_api_and_malformed_references(self):
        living = npc()
        self.assertEqual(equipment_layout(living), "unknown")
        self.assertEqual(equipment_models(living), self.blank)
        living.weapon_item_id = living.offhand_item_id
        self.assertEqual(equipment_models(living, self.api), self.blank)
        living.offhand_item_id = 0
        for ref in (0, -1, True, 1.0, None, "PRIVATE", 1 << 16):
            living.weapon_item_id = ref
            self.assertEqual(equipment_models(living, self.api), self.blank)
        self.api.PyItem.assert_not_called()

    def test_unverified_descriptor_is_skipped(self):
        class NoDeclaration(Record):
            touched = False

            @property
            def equipment(self):
                self.touched = True
                raise RuntimeError("PRIVATE")

        living = npc(NoDeclaration)
        self.assertEqual(equipment_layout(living), "unknown")
        self.assertEqual(equipment_models(living), self.blank)
        self.assertFalse(living.touched)

    def test_indexed_data_rejects_bad_number_and_bad_shape(self):
        living = npc()
        living.equipment = self.table
        items = self.table.items_union.items
        for bad in (0, -1, "PRIVATE", True, 2.0, 1 << 32):
            items[5].model_file_id = bad
            result = equipment_models(living)
            self.assertIsNone(result["feet"])
            self.assertEqual(result["head"], 14)
            self.assertEqual(result["hands"], 16)
        self.table.items_union.items = items[1:]
        self.assertEqual(equipment_models(living), self.blank)

    def test_privacy_and_confirmation(self):
        for attr, value in (("agent_model_type", 0x3000), ("login_number", 5),
                            ("is_npc", False), ("is_player", True), ("player_number", None),
                            ("login_number", False), ("agent_id", 0)):
            living = npc()
            setattr(living, attr, value)
            self.assertEqual(equipment_models(living, self.api), self.blank)
        self.api.PyItem.assert_not_called()
        for attr, value in (("agent_item_id", 0), ("item_id", 1), ("item_type", Record(ToInt=lambda: 24)),
                            ("model_file_id", 0), ("model_file_id", True), ("model_file_id", 1 << 32),
                            ("is_inventory_item", True), ("is_storage_item", True),
                            ("is_offered_in_trade", True), ("equipped", 0)):
            def lookup(ref):
                result = item(ref)
                if ref == 43101:
                    setattr(result, attr, value)
                return result
            self.api.PyItem.side_effect = lookup
            self.assertEqual(equipment_models(npc(), self.api), self.blank | {"offhand": 211})
        self.api.PyItem.side_effect = RuntimeError("PRIVATE")
        self.assertEqual(equipment_models(npc(), self.api), self.blank)

    def test_equipped_is_a_byte_and_slot_domains_are_distinct(self):
        living = npc()
        def lookup(ref):
            entry = item(ref)
            entry.equipped = 2
            return entry
        self.api.PyItem.side_effect = lookup
        self.assertEqual(equipment_models(living, self.api), self.blank | {"weapon": 188, "offhand": 211})
        self.api.PyItem.reset_mock()
        living.weapon_item_type, living.offhand_item_type = 24, 27
        self.assertEqual(equipment_models(living, self.api), self.blank)
        self.api.PyItem.assert_not_called()
        living.weapon_item_type = living.weapon_type  # Agent.weapon_type is another enum.
        self.assertEqual(equipment_models(living, self.api), self.blank)
        self.api.PyItem.assert_not_called()

    def test_hand_or_subject_changes_and_torn_table_are_unknown(self):
        for attr in ("weapon_item_id", "offhand_item_id", "weapon_type", "agent_id",
                     "player_number", "login_number"):
            living = npc()

            def lookup(ref):
                setattr(living, attr, 57)
                return item(ref)
            self.api.PyItem.side_effect = lookup
            self.assertEqual(equipment_models(living, self.api), self.blank)
        living = npc(packed())
        living.read_table = Mock(side_effect=[self.table, None])
        self.assertEqual(equipment_models(living), self.blank)

    def test_signal_triggers_check_without_export_or_spurious_revision(self):
        living = npc()
        book = ProfileBook()
        def frame(t):
            row = dict(native=7839, npc=True, login=0, model=217, allegiance=3,
                       x=2, y=4, weapon_signal=equipment_signal(living))
            return book.observe(t, [row], lambda key: equipment_models(living, self.api))
        first = frame(0)
        self.assertNotIn("43101", json.dumps(first))
        self.assertNotIn("weapon_signal", json.dumps(first))
        self.assertIsNone(frame(500)["entities"][0]["change"])
        self.assertEqual(self.api.PyItem.call_count, 2)
        living.offhand_item_id = 43103
        self.assertIsNone(frame(1000)["entities"][0]["change"])
        self.assertEqual(self.api.PyItem.call_count, 4)
        living.offhand_item_id = 0
        changed = frame(1500)["entities"][0]["change"]
        self.assertIsNone(changed["values"]["offhand"])
        self.assertEqual(changed["values"]["weapon"], 188)
