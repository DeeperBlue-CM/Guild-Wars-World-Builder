"""SYN-PREFLIGHT-G-01. Inert declarations, no imported host or recordings."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/py4gw"))
import check_reforged as preflight


def methods(spec, static=False):
    lines = []
    for name, argc in spec.items():
        args = ", ".join(f"x{i}" for i in range(argc))
        lines.append(("    @staticmethod\n    " if static else "") + f"def {name}({args}): ...\n")
    return "".join(lines)


CONTEXT = """
class AgentLivingStruct:
    _fields_ = [('weapon_item_id',c_uint16), ('offhand_item_id',c_uint16),
                ('weapon_item_type',c_uint8), ('offhand_item_type',c_uint8)]
class DyeInfoStruct:
    _pack_ = 1
    _fields_ = [('dye_tint',c_uint8), ('dye1',c_uint8,4), ('dye2',c_uint8,4),
                ('dye3',c_uint8,4), ('dye4',c_uint8,4)]
class ItemDataStruct:
    _pack_ = 1
    _fields_ = [('model_file_id',c_uint32), ('type',c_uint32), ('dye',DyeInfoStruct),
                ('value',c_uint32), ('interaction',c_uint32)]
"""

ITEM = """
class ItemTypeClass:
    def ToInt(self): ...
class PyItem:
    item_id: int
    agent_item_id: int
    item_type: ItemTypeClass
    model_file_id: int
    equipped: int
    is_inventory_item: bool
    is_storage_item: bool
    is_offered_in_trade: bool
    def __init__(self, ref): ...
"""


class PreflightTests(unittest.TestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory(prefix="PRIVATE-")
        self.addCleanup(private.cleanup)
        self.root = Path(private.name)
        self.core, self.stubs = self.root / "Py4GWCoreLib", self.root / "stubs"
        self.stubs.mkdir()
        self.layout = self.core / "native_src/context/AgentContext.py"
        self.table = self.core / "native_src/internals/string_table.py"
        self.layout.parent.mkdir(parents=True)
        self.table.parent.mkdir()
        self.layout.write_text(CONTEXT)
        self.table.write_text("def _decode_codepoints_segment(segment, table=None): ...")
        exports = ["raise RuntimeError('PRIVATE')", "import PyItem"]
        for module, calls in (preflight.CORE | {"Effect": {"GetEffects": 1}, "Skill": {"GetID": 1}}).items():
            cls = "Effects" if module == "Effect" else module
            if module == "Agent":
                calls = calls | {"GetEncNameByID": 1}
            exports.append(f"from .{module} import *")
            body = methods(calls) if module == "Dialog" else f"class {cls}:\n" + methods(calls, True)
            (self.core / (module + ".py")).write_text(body)
        for module, calls in preflight.NATIVE.items():
            exports.append("import " + module)
            body = methods(calls)
            if module == "PyAgentEvents":
                body += "class PyRawAgentEvent:\n"
                for field in ("timestamp", "event_type", "agent_id", "value", "target_id", "float_value"):
                    body += f"    {field}: int\n"
                body += "    def as_tuple(self): ...\n"
            (self.stubs / (module + ".pyi")).write_text(body)
        (self.core / "__init__.py").write_text("\n".join(exports))
        (self.stubs / "PyAgent.pyi").write_text("def get_agent_enc_name(agent_id): ...")
        (self.stubs / "PyItem.pyi").write_text(ITEM)
        (self.stubs / "PyEffects.pyi").write_text(
            "class EffectType:\n    skill_id: int\nclass PyEffects:\n"
            "    def __init__(self, agent): ...\n    def GetEffects(self): ...\n")
        (self.stubs / "PySkill.pyi").write_text(
            "class SkillID:\n    id: int\nclass Skill:\n    id: SkillID\n"
            "    def __init__(self, name: str): ...\n")

    def check(self, code, *options):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(preflight.main([str(self.root), *options]), code)
        self.assertNotIn("PRIVATE", output.getvalue())
        self.assertNotIn(str(self.root), output.getvalue())
        return output.getvalue()

    def test_incompatible_table_does_not_disable_hand_models(self):
        text = self.check(0)
        self.assertIn("incompatible (19/16 octets)", text)
        self.assertIn("Mains via PyItem · déclarations présentes", text)
        self.assertEqual(list(preflight.audit(self.root)), [])

    def test_new_layout_is_never_certified_and_decoder_is_optional(self):
        self.layout.write_text(CONTEXT.replace("('type',c_uint32)", "('type',c_uint8)"))
        self.table.write_text("def _decode_codepoints_segment(a, b): ...")
        text = self.check(0)
        self.assertIn("disposition complète à vérifier", text)
        self.assertIn("facultatif · non confirmé", text)
        self.layout.write_text(CONTEXT.replace("('dye2',c_uint8,4)", "('dye2',c_uint8,6)"))
        self.assertIn("indexé · inconnue", self.check(0))

    def test_missing_optional_groups_are_visible_even_with_override(self):
        (self.stubs / "PyAgent.pyi").write_text("def get_agent_enc_name(agent_id, other): ...")
        (self.stubs / "PySkill.pyi").write_text("def PRIVATE(\n")
        (self.stubs / "PyItem.pyi").write_text(ITEM.replace("model_file_id", "model_id"))
        for result in (self.check(1), self.check(0, "--allow-degraded")):
            for name in ("Noms numériques", "Effets du groupe", "Mains via PyItem"):
                self.assertIn(name + " · déclarations incomplètes", result)

    def test_required_baseline_cannot_be_waived(self):
        (self.core / "AgentArray.py").write_text("raise RuntimeError('PRIVATE')")
        self.assertIn("AgentArray.GetEnemyArray", self.check(1, "--allow-degraded"))

    def test_wrong_recipient_schema_and_transient_reference_width(self):
        path = self.stubs / "PyEffects.pyi"
        path.write_text(path.read_text().replace("skill_id", "effect_id"))
        self.layout.write_text(CONTEXT.replace("c_uint16", "c_uint32"))
        text = self.check(1)
        self.assertIn("Effets du groupe · déclarations incomplètes", text)
        self.assertIn("Mains via PyItem · déclarations incomplètes", text)
