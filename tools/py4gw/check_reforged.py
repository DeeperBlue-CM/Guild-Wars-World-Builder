"""Audit declarations in an offline Reforged source tree. Never load the host."""
import argparse
import ast
from pathlib import Path
import sys
import warnings

# Positional arguments supplied by the widget. Include optional capabilities.
CORE = {
    "Map": dict(IsMapReady=0, GetMapID=0, GetInstanceUptime=0, GetMapName=1),
    "AgentArray": dict(GetAgentArray=0, GetNeutralArray=0, GetAllyArray=0, GetEnemyArray=0,
                       GetNPCMinipetArray=0, GetGadgetArray=0),
    "Agent": dict(GetAgentByID=1, GetLivingAgentByID=1, GetGadgetID=1, GetModelID=1),
    "Quest": dict(GetActiveQuest=0, IsQuestCompleted=1),
    "Dialog": dict(get_active_dialog=0, get_active_dialog_buttons=0),
}
NATIVE = {"PyAgentEvents": dict(is_enabled=0, peek_events=0), "PySystem": dict(get_tick_count64=0)}


def declarations(path):
    try:
        # Parser warnings can include excerpts of an untrusted source.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            warnings.simplefilter("ignore", DeprecationWarning)
            return ast.parse(path.read_text(encoding="utf-8-sig")).body
    except (OSError, ValueError, SyntaxError, RecursionError):
        return []


def members(body, name):
    return next((node.body for node in body if isinstance(node, ast.ClassDef) and node.name == name), [])


def accepts(node, argc, static):
    if not isinstance(node, ast.FunctionDef):
        return False
    if static and not any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in node.decorator_list):
        return False
    args = node.args
    total = len(args.args) + len(args.posonlyargs)
    return (total - len(args.defaults) <= argc and (argc <= total or args.vararg is not None)
            and None not in args.kw_defaults)


def baseline(root):
    core = root / "Py4GWCoreLib"
    exports = declarations(core / "__init__.py")
    for name, calls in (CORE | NATIVE).items():
        static = name in CORE and name != "Dialog"
        if name in NATIVE:
            body = declarations(root / "stubs" / (name + ".pyi"))
            if not _native(exports, name):
                yield "host." + name
        else:
            body = declarations(core / (name + ".py"))
            if static:
                if not _export(exports, name, name):
                    yield "host." + name
                body = members(body, name)
        for method, argc in calls.items():
            if not any(accepts(n, argc, static) and n.name == method for n in body):
                yield name + "." + method
        if name == "PyAgentEvents":
            raw = members(body, "PyRawAgentEvent")
            fields = [n.target.id for n in raw if isinstance(n, ast.AnnAssign)
                      and isinstance(n.target, ast.Name)]
            if fields[:6] != ["timestamp", "event_type", "agent_id", "value", "target_id", "float_value"]:
                yield "PyRawAgentEvent.fields"
            if not any(accepts(n, 1, False) and n.name == "as_tuple" for n in raw):
                yield "PyRawAgentEvent.as_tuple"


def _function(body, name, argc, static=False):
    return any(accepts(n, argc, static) and n.name == name for n in body)


def _attribute(body, name, annotation):
    return any(isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)
               and n.target.id == name and isinstance(n.annotation, ast.Name)
               and n.annotation.id == annotation for n in body)


def _export(exports, module, name):
    return any(isinstance(n, ast.ImportFrom) and n.level == 1 and n.module == module
               and any(a.name == "*" or (a.name == name and a.asname in (None, name))
                       for a in n.names) for n in exports)


def _native(exports, name):
    return any(isinstance(n, ast.Import) and any(a.name == name and a.asname in (None, name)
                                                for a in n.names) for n in exports)


def _assignment(body, name):
    return next((n.value for n in body if isinstance(n, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == name for t in n.targets)), None)


def _fields(body):
    """Return only literal field names and types. Never evaluate a declaration."""
    entries = _assignment(body, "_fields_")
    if not isinstance(entries, (ast.List, ast.Tuple)):
        return {}
    result = {}
    for pair in entries.elts:
        if not isinstance(pair, ast.Tuple) or len(pair.elts) < 2:
            return {}
        key, kind = pair.elts[:2]
        if not isinstance(key, ast.Constant) or type(key.value) is not str or key.value in result:
            return {}
        result[key.value] = kind.id if isinstance(kind, ast.Name) else None
    return result


def indexed_layout(context):
    """Diagnose the C2 mismatch. A future declaration alone cannot certify ABI compatibility."""
    entry, dye = (members(context, name) for name in ("ItemDataStruct", "DyeInfoStruct"))
    if not all(isinstance(pack := _assignment(body, "_pack_"), ast.Constant) and pack.value == 1
               for body in (entry, dye)):
        return "inconnue"
    parts = _assignment(dye, "_fields_")
    if (list(_fields(dye).items()) != [(k, "c_uint8") for k in ("dye_tint", "dye1", "dye2", "dye3", "dye4")]
            or len(parts.elts[0].elts) != 2 or not all(
                len(row.elts) == 3 and isinstance(row.elts[2], ast.Constant) and row.elts[2].value == 4
                for row in parts.elts[1:])):
        return "inconnue"
    fields = _fields(entry)
    if (list(fields) != ["model_file_id", "type", "dye", "value", "interaction"]
            or fields["dye"] != "DyeInfoStruct"
            or any(fields[k] != "c_uint32" for k in ("model_file_id", "value", "interaction"))
            or any(len(row.elts) != 2 for row in _assignment(entry, "_fields_").elts)):
        return "inconnue"
    if fields["type"] == "c_uint32":
        return "incompatible (19/16 octets)"
    if fields["type"] == "c_uint8":
        return "16 octets attendus, disposition complète à vérifier"
    return "inconnue"


def capabilities(root):
    """Inspect optional declaration groups, returning fixed public messages only."""
    core, stubs = root / "Py4GWCoreLib", root / "stubs"
    exports = declarations(core / "__init__.py")
    context = declarations(core / "native_src/context/AgentContext.py")
    hands = _fields(members(context, "AgentLivingStruct"))
    item = declarations(stubs / "PyItem.pyi")
    record = members(item, "PyItem")
    effects = declarations(stubs / "PyEffects.pyi")
    skill = declarations(stubs / "PySkill.pyi")
    table = declarations(core / "native_src/internals/string_table.py")
    checks = {
        "Noms numériques": (
            _function(members(declarations(core / "Agent.py"), "Agent"), "GetEncNameByID", 1, True)
            and _function(declarations(stubs / "PyAgent.pyi"), "get_agent_enc_name", 1)),
        "Effets du groupe": (
            _export(exports, "Effect", "Effects") and _export(exports, "Skill", "Skill")
            and _function(members(declarations(core / "Effect.py"), "Effects"), "GetEffects", 1, True)
            and _function(members(declarations(core / "Skill.py"), "Skill"), "GetID", 1, True)
            and _function(members(effects, "PyEffects"), "__init__", 2)
            and _function(members(effects, "PyEffects"), "GetEffects", 1)
            and _attribute(members(effects, "EffectType"), "skill_id", "int")
            and _attribute(members(skill, "Skill"), "id", "SkillID")
            and _attribute(members(skill, "SkillID"), "id", "int")
            and any(accepts(n, 2, False) and n.name == "__init__"
                    and len(args := n.args.posonlyargs + n.args.args) == 2
                    and isinstance(args[1].annotation, ast.Name) and args[1].annotation.id == "str"
                    for n in members(skill, "Skill"))),
        "Mains via PyItem": (
            _native(exports, "PyItem")
            and all(hands.get(slot + "_item_id") == "c_uint16"
                    and hands.get(slot + "_item_type") == "c_uint8" for slot in ("weapon", "offhand"))
            and _function(record, "__init__", 2)
            and _function(members(item, "ItemTypeClass"), "ToInt", 1)
            and _attribute(record, "item_type", "ItemTypeClass")
            and all(_attribute(record, k, "int")
                    for k in ("item_id", "agent_item_id", "model_file_id", "equipped"))
            and all(_attribute(record, k, "bool")
                    for k in ("is_inventory_item", "is_storage_item", "is_offered_in_trade"))),
    }
    return checks, _function(table, "_decode_codepoints_segment", 1), indexed_layout(context)


def audit(root):
    yield from baseline(root)
    checks, _, _ = capabilities(root)
    yield from (name for name, ok in checks.items() if not ok)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("tree", type=Path, help="Local root with Py4GWCoreLib and stubs")
    cli.add_argument("--allow-degraded", action="store_true",
                     help="Permit missing optional names, party effects or hand model declarations.")
    args = cli.parse_args(argv)
    issues = list(baseline(args.tree))
    checks, decoder, layout = capabilities(args.tree)
    if issues:
        print("Socle incomplet · " + ", ".join(issues))
    else:
        count = sum(map(len, CORE.values())) + sum(map(len, NATIVE.values()))
        print(f"Socle · {count} appels et structure des événements déclarés")
    for name, ok in checks.items():
        print(name + (" · déclarations présentes" if ok else " · déclarations incomplètes"))
    print("Décodeur local facultatif · " + ("déclaré" if decoder else "non confirmé"))
    print("Équipement indexé · " + layout)
    print("Contrôle statique uniquement. Accès aux objets et couverture des effets non vérifiés en jeu.")
    degraded = not all(checks.values())
    if degraded:
        print("Mode dégradé · certaines données peuvent rester inconnues.")
    return int(bool(issues) or (degraded and not args.allow_degraded))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
