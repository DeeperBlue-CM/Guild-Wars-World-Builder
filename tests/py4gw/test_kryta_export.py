"""SYN-EXPORT-01. Synthetic values only. No target installation or game data."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"))
from gwwb_world.kryta_export import TARGET, build_export
from gwwb_world.visit import encode_visit


def _visit(category="gadget", *, v2=False, source="synthetic", context=1, **values):
    observation = dict(local_id=1, model_id=7, x=2.25, y=-4, plane=0, z=None, dialogue_ref=None)
    sample = dict(t_ms=0, observations=[observation])
    if v2:
        sample.update(quests=[dict(id=8, state="unknown")], dialogue=None)
    if category == "dialogue":
        observation["dialogue_ref"] = 9
        sample["dialogue"] = dict(id=9, text="PRIVATE_TEST", choices=[], selected=None)
    observation.update(values)
    return encode_visit((12, category, context, 1), source, 100, [sample])


def _decision(data, i=1, living=False):
    agent = dict(recorded_agent=i, recorded_seq=i, what="SYN-01", direction=[1, 0],
                 load_phase="before_player")
    if living:
        agent.update(kind="living", definition=31, name=None, level=None, speed=2.5,
                     team="TEST", items=[], weapons=[None, None], properties=[], moved=False)
    else:
        agent.update(kind="gadget", model=16, h0027=1, flags=0)
    return dict(approved=True, visit=sha256(data).hexdigest(), sample=0, local_id=1,
                observed_model=7, agent=agent)


def _review(*placements):
    return dict(version=1, target=dict(TARGET), map_id=12, context=1, source="synthetic",
                reviewer=1, revision=1, approved=True, placements=list(placements),
                ranges=dict(living=10, gadget=20, ground_item=30, map_object=40),
                definitions=[], gadget_models=[dict(model=16, message="0x0108", dword1=None,
                                                    dword2=None, byte=None, name=None, recorded="SYN-01")])


def _living_definition():
    return dict(id=31, model_file=4, h000a=0, visual=3, h0012=1, flags=0, profession=1,
                level=2, name=[42], model_files=[4], health=None, energy=None, recorded="SYN-02")


class ExportTests(unittest.TestCase):
    def test_exact_shape_reproducibility_and_privacy(self):
        data, unrelated = _visit(), _visit("dialogue", v2=True)
        decision = _decision(data)
        review = _review(decision, dict(_decision(unrelated), approved=False))
        original = deepcopy(review)
        payload, report = build_export([data, unrelated], review)
        self.assertEqual((payload, report), build_export([unrelated, data, data], review))
        self.assertEqual(review, original)
        self.assertEqual(sha256(payload).hexdigest(), report["sha256"])
        document = json.loads(payload)
        self.assertEqual(set(document), {"map_id", "note", "information", "ranges",
                                         "definitions", "gadget_models", "agents"})
        self.assertEqual(document["agents"], [dict(decision["agent"], x=2.25, y=-4, plane=0)])
        self.assertEqual(document["gadget_models"], review["gadget_models"])
        self.assertEqual(report["included"][0]["observed_model"], 7)
        self.assertEqual(report["diff"]["agents"]["added"], [1])
        self.assertEqual(report["excluded"][0]["reason"], "not_reviewed")
        for token in ("PRIVATE_TEST", "dialogue_ref", "quests"):
            self.assertNotIn(token.encode(), payload)
        self.assertNotIn("PRIVATE_TEST", json.dumps(report))

    def test_v2_living_and_reviewed_groups_remain_separate(self):
        npc, enemy = _visit("npc", v2=True), _visit("enemy", v2=True, x=9)
        review = _review(_decision(enemy, 3, True), _decision(npc, 2, True))
        review["definitions"] = [_living_definition()]
        review["groups"] = [dict(id=4, approved=True, members=[3, 2]),
                            dict(id=5, approved=True, members=[2, 99])]
        payload, report = build_export([npc, enemy], review)
        document = json.loads(payload)
        self.assertEqual([row["recorded_agent"] for row in document["agents"]], [2, 3])
        self.assertEqual(document["definitions"], review["definitions"])
        self.assertEqual(document["gadget_models"], [])
        self.assertNotIn("groups", document)
        self.assertEqual(report["groups_sidecar_only"], [dict(id=4, members=[2, 3])])
        self.assertEqual(report["excluded"][0]["group"], 1)

    def test_scope_and_reference_fail_closed(self):
        data = _visit()
        for update in (dict(approved=1), dict(approved=False), dict(source="py4gw-reforged"),
                       dict(target=dict(TARGET, head="0" * 40)), dict(ranges={}), dict(version=True)):
            with self.assertRaises(ValueError):
                build_export([data], dict(_review(_decision(data)), **update))
        with self.assertRaises(ValueError):
            build_export([data[:-1]], _review(_decision(data)))
        for values in (dict(approved=False), dict(sample=1), dict(local_id=True),
                       dict(local_id=2), dict(visit="0" * 64), dict(observed_model=8)):
            payload, report = build_export([data], _review(dict(_decision(data), **values)))
            self.assertIsNone(payload)
            self.assertTrue(report["excluded"])

    def test_coordinate_and_context_exclusions(self):
        for data, reason in [
            (_visit(plane=None), "unknown_plane"), (_visit(plane=65536), "integer_out_of_range"),
            (_visit(model_id=None), "unknown_model"), (_visit(x=0.1), "lossy_f32"),
            (_visit(x=2**24 + 1), "lossy_f32"), (_visit(context=2), "wrong_scope"),
            (_visit("dialogue", v2=True), "unsupported_category"),
            (_visit(source="py4gw-reforged"), "wrong_scope"),
        ]:
            with self.subTest(reason=reason):
                payload, report = build_export([data], _review(_decision(data)))
                self.assertIsNone(payload)
                self.assertIsNone(report["diff"])
                self.assertEqual(report["excluded"][0]["reason"], reason)

    def test_missing_metadata_and_overrides_rejected(self):
        data = _visit()
        for values in [dict(flags=True), dict(h0027=None), dict(what="PRIVATE_TEST"), dict(model=99),
                       dict(name="PRIVATE_TEST"), dict(direction=[0, 0]), dict(load_phase="unknown"),
                       dict(x=1), dict(recorded_seq=2**32)]:
            decision = _decision(data)
            decision["agent"].update(values)
            payload, report = build_export([data], _review(decision))
            self.assertIsNone(payload)
            self.assertNotIn("PRIVATE_TEST", json.dumps(report))
        review = _review(_decision(data))
        review["gadget_models"][0]["dword1"] = 3
        with self.assertRaises(ValueError):
            build_export([data], review)
        review["gadget_models"][0].update(message="0x0107", dword2=4, byte=2, name=[5])
        self.assertIsNotNone(build_export([data], review)[0])
        review["gadget_models"] *= 2
        with self.assertRaises(ValueError):
            build_export([data], review)

    def test_malformed_living_never_silently_stripped(self):
        data = _visit("npc")
        review = _review(_decision(data, 1, True))
        self.assertEqual(build_export([data], review)[1]["excluded"][0]["reason"], "missing_definition")
        review["definitions"] = [_living_definition()]
        for update in (dict(properties=[{}]), dict(team="X"), dict(items=[{}]), dict(weapons=[0, None]),
                       dict(moved=1), dict(name=[65536])):
            broken = deepcopy(review)
            broken["placements"][0]["agent"].update(update)
            self.assertIsNone(build_export([data], broken)[0])
        review["definitions"][0]["health"] = 2**31
        with self.assertRaises(ValueError):
            build_export([data], review)

    def test_conflicts_excluded_without_blocking_other_reviewed_placements(self):
        first, second = _visit(), _visit(x=8)
        review = _review(_decision(first), _decision(first, 2), _decision(second, 3))
        payload, report = build_export([first, second], review)
        self.assertEqual(len(json.loads(payload)["agents"]), 1)
        self.assertEqual(report["included"][0]["recorded_agent"], 3)
        self.assertEqual([e["placement"] for e in report["excluded"] if "placement" in e], [0, 1])
        self.assertIsNone(build_export([first, second], _review(_decision(first), _decision(second)))[0])

    def test_diff_against_supplied_subset_only(self):
        first, second, third = _visit(), _visit(x=8), _visit(x=11)
        old, _ = build_export([first, second], _review(_decision(first), _decision(second, 2)))
        review = _review(_decision(second), _decision(third, 3))
        new, report = build_export([second, third], review, old)
        self.assertEqual(report["diff"]["agents"], dict(added=[3], changed=[1], removed=[2]))
        self.assertEqual(report["diff"]["baseline_sha256"], sha256(old).hexdigest())
        self.assertEqual(build_export([second, third], review, new)[1]["diff"]["agents"],
                         dict(added=[], changed=[], removed=[]))
        for invalid in [b"null", old.replace(b'"map_id":12', b'"map_id":13'),
                        old.replace(b'"map_id":12', b'"map_id":12,"map_id":12')]:
            with self.assertRaises(ValueError):
                build_export([second, third], review, invalid)
