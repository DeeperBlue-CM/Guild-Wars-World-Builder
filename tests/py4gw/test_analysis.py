"""SYN-ATLAS-ANALYSIS-01-v1 and SYN-A2-01: offline synthetic, validated visits."""

import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"))
from gwwb_world.analysis import analyze
from gwwb_world.visit import decode_visit, encode_visit


def obs(local=1, model=17, x=0, y=0, plane=0, ref=None):
    return dict(local_id=local, model_id=model, x=x, y=y, plane=plane, z=None, dialogue_ref=ref)


def sample(t, observations, state="active", dialogue=None):
    quests = None if state is None else [dict(id=11, state=state)]
    return dict(t_ms=t, observations=observations, quests=quests, dialogue=dialogue)


def visit(samples, category="npc", slot=1, context=1, map_id=8, source="synthetic"):
    data = encode_visit((map_id, category, context, slot), source, samples[-1]["t_ms"], samples)
    return decode_visit(data)


def route():
    return [sample(i*250, [obs(x=x, y=y)]) for i, (x, y) in enumerate(
        [(0, 0), (100, 0), (100, 100), (0, 0), (100, 0), (100, 100), (0, 0)])]


def enemies(slot=1, offset=0, **kwargs):
    return visit([sample(0, [obs(1, x=offset), obs(2, 18, x=offset+100)])],
                 category="enemy", slot=slot, **kwargs)


def talk(t, ident=99, selected=None, text="Bonjour"):
    choices = [dict(id=1, text="Ouvrir"), dict(id=2, text=None)]
    return sample(t, [obs(ref=ident)], dialogue=dict(id=ident, text=text,
                                                     choices=choices, selected=selected))


class AnalysisTests(unittest.TestCase):
    def test_round_trip_all_evidence_and_determinism(self):
        visits = [visit(route()), enemies(), enemies(2),
                  visit([sample(0, [obs(model=30)], "absent")], context=2),
                  visit([talk(0, selected=1), talk(1, 100)], category="dialogue")]
        before = copy.deepcopy(visits)
        report = analyze(visits)
        self.assertEqual(visits, before)
        self.assertEqual(json.loads(json.dumps(report, allow_nan=False)), report)
        self.assertEqual(report, analyze(visits))
        for key in ("patrols", "groups", "dialogues", "conditions", "gaps"):
            self.assertTrue(report[key], key)
            for record in report[key]:
                self.assertTrue(record["evidence"])
                for ref in [record, *record["evidence"]]:
                    s = visits[ref["visit"]]["samples"][ref["sample"]]
                    self.assertEqual(ref["t_ms"], s["t_ms"])
            self.assertEqual(analyze([])[key], [])

    def test_two_cycles_and_variation_in_sampling(self):
        samples = route()
        samples.insert(4, sample(800, [obs(x=20)]))
        samples.insert(5, sample(820, [obs(x=20)]))
        patrol, = analyze([visit(samples)])["patrols"]
        self.assertEqual((patrol["loops"], patrol["plane"], patrol["end_ms"]), (2, 0, 1500))
        self.assertEqual(patrol["path"][4], [20, 0])
        self.assertEqual(len(patrol["evidence"]), len(samples))

    def test_patrol_rejects_breaks_and_false_matches(self):
        for field, value in (("local_id", 9), ("model_id", 44), ("model_id", None),
                             ("plane", 1), ("plane", None), ("x", 4000)):
            with self.subTest(field=field, value=value):
                samples = route()
                samples[3]["observations"][0][field] = value
                self.assertFalse(analyze([visit(samples)])["patrols"])
        for alteration in ("pause", "gap", "tie", "lost", "quest", "reverse"):
            with self.subTest(alteration=alteration):
                samples = route()
                if alteration == "pause":
                    samples = [sample(i, [obs()]) for i in range(10)]
                elif alteration == "gap":
                    for s in samples[3:]:
                        s["t_ms"] += 5000
                elif alteration == "tie":
                    samples[3]["t_ms"] = samples[2]["t_ms"]
                elif alteration == "lost":
                    samples[3]["observations"] = []
                elif alteration == "quest":
                    samples[3]["quests"][0]["state"] = "completed"
                elif alteration == "reverse":
                    samples[4]["observations"], samples[5]["observations"] = (
                        samples[5]["observations"], samples[4]["observations"])
                self.assertFalse(analyze([visit(samples)])["patrols"])
        self.assertFalse(analyze([visit(route()[:4]), visit(route()[3:], slot=2)])["patrols"])
        self.assertFalse(analyze([visit(route(), category="gadget")])["patrols"])

    def test_v1_patrol_and_dialogue_reference_preserve_unknowns(self):
        old = [dict(t_ms=s["t_ms"], observations=s["observations"]) for s in route()]
        v1 = visit(old)
        ref = visit([dict(t_ms=0, observations=[obs(ref=100)])], category="dialogue")
        report = analyze([v1, ref])
        self.assertEqual(len(report["patrols"]), 1)
        dialogue, = report["dialogues"]
        self.assertIsNone(dialogue["text"])
        self.assertEqual(dialogue["choices"], [])
        self.assertIn("quest", {g["kind"] for g in report["gaps"]})

    def test_first_sightings_and_distinct_slot_corroboration(self):
        report = analyze([enemies(), enemies(2, 50), enemies(2, 50)])
        group = report["groups"][0]
        self.assertEqual(group["members"], [1, 2])
        self.assertEqual(group["models"], [17, 18])
        self.assertEqual(group["repeats"], 1)
        self.assertTrue(group["corroborated"])
        self.assertEqual(group["x"], 50)
        self.assertEqual([r["visit"] for r in group["evidence"]], [0, 1])
        self.assertNotIn("spawn", group)

    def test_incompatible_first_sightings_never_corroborate(self):
        for other in [enemies(), enemies(2, 101), enemies(2, map_id=20), enemies(2, context=2),
                      enemies(2, source="py4gw-reforged"),
                      visit([sample(0, [obs(), obs(2, 21)])], "enemy", 2),
                      visit([sample(0, [obs(), obs(2, 18)], "absent")], "enemy", 2),
                      visit([sample(0, [obs(plane=1), obs(2, 18, plane=1)])], "enemy", 2)]:
            with self.subTest(other=other):
                report = analyze([enemies(), other])
                self.assertFalse(any(g["corroborated"] for g in report["groups"]))
                self.assertIn("group", {g["kind"] for g in report["gaps"]})

    def test_a2_duplicate_measurements_are_preserved_but_never_corroborate(self):
        copies = [enemies(), enemies(2),
                  visit([sample(500, [obs(72, 18, x=100), obs(42), obs(5, 555, x=900)])],
                        "enemy", slot=3)]
        report = analyze(copies)
        self.assertEqual(len(report["groups"]), 3)
        original, *duplicates = report["groups"]
        self.assertIsNone(original["duplicate_of"])
        for item in report["groups"]:
            self.assertEqual(item["repeats"], 0)
            self.assertFalse(item["corroborated"])
            self.assertIsNone(item["independent"])
            self.assertEqual([r["visit"] for r in item["evidence"]], [item["visit"]])
        for copy_item in duplicates:
            self.assertEqual(copy_item["duplicate_of"], original["evidence"][0])
        gaps = [g for g in report["gaps"] if g["kind"] == "duplicate"]
        self.assertEqual([[r["visit"] for r in g["evidence"]] for g in gaps], [[1, 0], [2, 0]])
        self.assertEqual(gaps[-1]["evidence"][0]["members"], [42, 72])

    def test_a2_duplicates_do_not_inflate_a_distinct_nearby_repeat(self):
        reports = analyze([enemies(), enemies(2), enemies(3, 10), enemies(4, 10)])["groups"]
        self.assertEqual([r["repeats"] for r in reports], [1, 0, 1, 0])
        self.assertEqual([r["corroborated"] for r in reports], [True, False, True, False])
        self.assertTrue(all(r["independent"] is None for r in reports))
        self.assertEqual([e["visit"] for e in reports[0]["evidence"]], [0, 2])
        # A centroid alone cannot determine whether two measurements are copies.
        close = visit([sample(0, [obs(x=20), obs(2, 18, x=80)])], "enemy", 2)
        self.assertTrue(all(r["corroborated"] for r in analyze([enemies(), close])["groups"]))

    def test_group_references_use_each_visits_own_member_ids(self):
        other = visit([sample(0, [obs(1, model=999)]),
                       sample(300, [obs(1, model=999), obs(72, 18, x=90), obs(42)])],
                      "enemy", slot=2)
        visits = [enemies(), other]
        first, second = analyze(visits)["groups"]
        self.assertEqual(first["members"], [1, 2])
        self.assertEqual(second["members"], [42, 72])
        self.assertEqual(first["evidence"][1],
                         dict(visit=1, sample=1, t_ms=300, members=[42, 72]))
        self.assertEqual(second["evidence"], list(reversed(first["evidence"])))
        for ref in first["evidence"]:
            rows = visits[ref["visit"]]["samples"][ref["sample"]]["observations"]
            models = [o["model_id"] for o in rows if o["local_id"] in ref["members"]]
            self.assertEqual(sorted(models), first["models"])

    def test_first_sightings_exclude_unknowns_chains_and_crossings(self):
        self.assertFalse(analyze([visit([sample(0, [obs(), obs(2)])])])["groups"])
        for other in (obs(2, plane=None), obs(2, plane=1), obs(2, x=201), obs(2, model=None)):
            self.assertFalse(analyze([visit([sample(0, [obs(), other])], "enemy")])["groups"])
        chain = visit([sample(0, [obs(), obs(2, x=180), obs(3, x=360)])], "enemy")
        self.assertEqual(analyze([chain])["groups"][0]["members"], [1, 2])
        crossing = visit([sample(0, [obs()]), sample(100, []), sample(200, [obs(), obs(2)])], "enemy")
        self.assertFalse(analyze([crossing])["groups"])

    def test_quest_comparison_retains_unknowns_and_counterexamples(self):
        positive = visit([sample(0, [obs(), obs(2, 18)])])
        negative = visit([sample(0, [obs(2, 18)], "absent")], context=2)
        conflict = visit([sample(20, [obs(), obs(2, 18)], "absent")], context=2, slot=2)
        unknown = visit([sample(0, [obs()], "unknown")], context=3)
        missing = visit([sample(0, [obs()], None)], context=4)
        report = analyze([positive, negative, conflict, unknown, missing])
        hypothesis, = report["conditions"]
        self.assertEqual(hypothesis["state"], "active")
        self.assertEqual(hypothesis["quest_id"], 11)
        self.assertEqual(hypothesis["model_id"], 17)
        self.assertEqual(hypothesis["unknowns"], 2)
        self.assertEqual(hypothesis["counterexamples"], [dict(visit=2, sample=0, t_ms=20)])
        self.assertIn("condition", {g["kind"] for g in report["gaps"]})

    def test_confounded_or_unmatched_quests_are_not_conditions(self):
        positive = visit([sample(0, [obs()])])
        negative = sample(0, [obs(model=44)], "absent")
        multiple = dict(negative, quests=negative["quests"] + [dict(id=12, state="active")])
        for other in [visit([negative], slot=2), visit([negative], context=2, category="gadget"),
                      visit([negative], context=2, map_id=40), visit([multiple], context=2),
                      visit([negative], context=2, source="py4gw-reforged"),
                      visit([sample(0, [obs(model=None)], "absent")], context=2),
                      visit([sample(0, [obs(model=44)], "unknown")], context=2)]:
            self.assertFalse(analyze([positive, other])["conditions"])

    def test_a2_quest_requires_same_known_plane_and_local_overlap(self):
        base = visit([sample(0, [obs(x=10)])])
        for x, y, plane, reason in [(99999, 0, 2, "plans différents"),
                                    (10, 0, 2, "plans différents"),
                                    (10, 0, None, "plan de navigation manque"),
                                    (99999, 0, 0, "Aucun point"),
                                    (210.001, 0, 0, "Aucun point"),
                                    (190, 180, 0, "Aucun point")]:
            with self.subTest(x=x, y=y, plane=plane):
                other = visit([sample(0, [obs(model=29, x=x, y=y, plane=plane)], "completed")],
                              context=2)
                report = analyze([base, other])
                self.assertEqual(report["conditions"], [])
                gaps = [g for g in report["gaps"] if g["kind"] == "coverage"]
                self.assertTrue(any(reason in g["detail"] for g in gaps))
                self.assertEqual([r["visit"] for r in gaps[0]["evidence"]], [0, 1])

    def test_a2_overlap_elsewhere_or_interpolated_does_not_count(self):
        # The visits share the location of 18, far from the model being tested.
        base = visit([sample(0, [obs(x=0), obs(2, 18, x=9000)])])
        control = visit([sample(0, [obs(2, 18, x=9000)], "absent"),
                         sample(500, [obs(2, 18, x=-9000)], "absent")], context=2)
        report = analyze([base, control])
        self.assertEqual(report["conditions"], [])
        self.assertTrue(any(g["kind"] == "coverage" for g in report["gaps"]))

    def test_a2_references_identify_locally_comparable_samples_only(self):
        base = visit([sample(0, [obs(x=3000), obs(2, 18, x=8000)]),
                      sample(150, [obs(x=-5, y=4)])])
        control = visit([sample(0, [obs(2, 18, x=8000)], "absent"),
                         sample(80, [obs(2, 18, x=195, y=4)], "absent")], context=2)
        far = visit([sample(80, [obs(x=3500)], "absent")], context=2, slot=2)
        other_plane = visit([sample(80, [obs(plane=2)], "absent")], context=2, slot=3)
        report = analyze([base, control, far, other_plane])
        self.assertEqual(report["thresholds"]["quest_radius"], 200)
        item = next(c for c in report["conditions"] if c["model_id"] == 17)
        self.assertEqual((item["x"], item["y"], item["plane"]), (-5, 4, 0))
        self.assertEqual(item["evidence"], [dict(visit=0, sample=1, t_ms=150),
                                           dict(visit=1, sample=1, t_ms=80)])
        self.assertEqual(item["counterexamples"], [])

    def test_partial_identity_cannot_supply_a_negative_control_or_hide_a_counterexample(self):
        positive = visit([sample(0, [obs(), obs(2, 18)])])
        partial = visit([sample(0, [obs(model=None), obs(2, 18)], "absent")], context=2)
        self.assertFalse(analyze([positive, partial])["conditions"])
        control = visit([sample(0, [obs(2, 18)], "absent")], context=2, slot=2)
        conflict = visit([sample(0, [obs(), obs(2, None)], "absent")], context=2, slot=3)
        condition, = analyze([positive, partial, control, conflict])["conditions"]
        self.assertEqual(condition["counterexamples"], [dict(visit=3, sample=0, t_ms=0)])
        self.assertEqual(condition["unknowns"], 2)

    def test_dialogue_choices_links_and_repeated_nodes(self):
        samples = [talk(0, selected=1), talk(1, 100), talk(2, selected=1), talk(3, 101)]
        report = analyze([visit(samples, "dialogue")])
        node = report["dialogues"][0]
        self.assertEqual(node["text"], "Bonjour")
        self.assertEqual(len(node["evidence"]), 2)
        chosen, unknown = node["choices"]
        self.assertEqual(chosen["text"], "Ouvrir")
        self.assertEqual(chosen["targets"], [100, 101])
        self.assertFalse(unknown["selected"])
        self.assertEqual(unknown["targets"], [])
        self.assertTrue(any(g["kind"] == "branch" and "choix 2" in g["title"]
                            for g in report["gaps"]))

    def test_dialogues_do_not_link_across_gaps_ties_or_visits(self):
        for suffix in ([], [talk(0, 100)], [talk(5000, 100)], [sample(5, []), talk(6, 100)]):
            report = analyze([visit([talk(0, selected=1), *suffix], "dialogue"),
                              visit([talk(1, 100)], "dialogue", slot=2)])
            self.assertTrue(report["dialogues"][0]["choices"][0]["selected"])
            self.assertFalse(report["dialogues"][0]["choices"][0]["targets"])

    def test_different_or_ambiguous_speakers_and_quest_states_split_dialogues(self):
        for case in ("local_id", "model_id", "plane", "jump", "multiple", "no-model",
                     "no-plane", "active-change", "unknown", "unavailable"):
            with self.subTest(case=case):
                samples = [talk(0, selected=1), talk(1, 100, selected=1), talk(2)]
                middle = samples[1]
                speaker = middle["observations"][0]
                if case in ("local_id", "model_id", "plane"):
                    speaker[case] += 1
                elif case == "jump":
                    speaker["x"] = 1001
                elif case == "multiple":
                    middle["observations"].append(obs(2, ref=100))
                elif case == "no-model":
                    speaker["model_id"] = None
                elif case == "no-plane":
                    speaker["plane"] = None
                elif case == "active-change":
                    middle["quests"][0]["state"] = "completed"
                elif case == "unknown":
                    for row in samples:
                        row["quests"][0]["state"] = "unknown"
                elif case == "unavailable":
                    for row in samples:
                        row["quests"] = None
                nodes = analyze([visit(samples, "dialogue")])["dialogues"]
                self.assertEqual([n["id"] for n in nodes], [99, 100, 99])
                self.assertFalse(any(c["targets"] for n in nodes for c in n["choices"]))
                if case in ("multiple", "no-model", "no-plane"):
                    self.assertIsNone(nodes[1]["evidence"][0]["local_id"])

    def test_dialogue_references_preserve_speaker_and_ignore_quest_order(self):
        samples = [talk(0, selected=1), talk(10, 100)]
        for sample_row in samples:
            sample_row["quests"].append(dict(id=12, state="completed"))
            sample_row["observations"][0]["local_id"] = 23
        samples[1]["quests"].reverse()
        first, second = analyze([visit(samples, "dialogue")])["dialogues"]
        self.assertEqual(first["local_id"], 23)
        choice = first["choices"][0]
        self.assertEqual(choice["targets"], [100])
        self.assertEqual(choice["evidence"][1], second["evidence"][0])
        self.assertEqual(choice["evidence"][1], dict(visit=0, sample=1, t_ms=10, local_id=23))
