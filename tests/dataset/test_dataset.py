"""D1 offline extractor on the fictional SYN-RUN-01 fixture. No game, host or network."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "tools" / "dataset"
sys.path.insert(0, str(DATASET))
from gwwb_dataset import DatasetError  # noqa: E402
from gwwb_dataset import export, privacy, runs, splits  # noqa: E402
from gwwb_dataset.reader import load_session  # noqa: E402
import syn_run_01  # noqa: E402


def lines(folder, name):
    return [json.loads(line) for line in (Path(folder) / name).read_text(encoding="ascii").splitlines()]


class Fixture:
    """One recording and one build shared by the read-only tests."""
    temp = None

    @classmethod
    def get(cls):
        if cls.temp is None:
            cls.temp = tempfile.TemporaryDirectory()
            base = Path(cls.temp.name)
            cls.paths = syn_run_01.generate(base / "home")
            cls.out = base / "dataset"
            export.build(cls.paths, cls.out)
            cls.records = {name: lines(cls.out, name) for name in export.JSONL}
            cls.quality = json.loads((cls.out / "quality.json").read_bytes())
            cls.split = json.loads((cls.out / "splits.json").read_bytes())
            cls.manifest = json.loads((cls.out / "manifest.json").read_bytes())
        return cls


def tearDownModule():
    if Fixture.temp is not None:
        Fixture.temp.cleanup()


class DatasetTest(unittest.TestCase):
    def setUp(self):
        self.f = Fixture.get()
        self.runs = {r["outcome"]: r for r in self.f.records["runs.jsonl"]}
        self.a, self.b = self.runs["success"], self.runs["abandoned"]

    def of(self, name, run):
        return [r for r in self.f.records[name] if r["run"] == run["run"]]

    def evidence(self):
        return {e["evidence"]: e for e in self.f.records["actions.jsonl"]}

    # Counts and order ---------------------------------------------------------

    def test_known_fixture_counts(self):
        f = self.f
        self.assertEqual(f.manifest["counts"], dict(runs=2, windows=26, observations=26, evidence=56,
                                                    outcomes=18, tracks=13, spans=4))
        self.assertEqual(sorted(self.runs), ["abandoned", "success"])
        self.assertTrue(self.a["complete"] and self.b["complete"])
        self.assertEqual((self.a["windows"], self.b["windows"]), (14, 12))
        self.assertEqual((self.a["start_ms"], self.a["end_ms"]), (2000, 10000))
        self.assertEqual((self.b["start_ms"], self.b["end_ms"]), (2000, 9500))
        self.assertEqual(self.a["maps"], [41, 42])
        self.assertEqual(self.a["checkpoints_reached"], ["CP1", "CP2", "CP3"])
        self.assertEqual(self.b["checkpoints_reached"], ["CP1", "CP2"])
        self.assertEqual(self.b["termination"]["reason"], "exit_map")
        self.assertEqual(self.b["patterns"]["interruptions"], 1)
        self.assertEqual(self.a["party_at_start"], {"hero": 1})
        sources = {s["source"]: s for s in f.quality["sources"]}
        self.assertEqual(sorted((s["frames"], s["events"], s["spans"]) for s in sources.values()),
                         [(19, 7, 3), (20, 3, 4)])
        self.assertEqual(f.quality["evidence"]["by_stage"], dict(inferred=1, observed_event=10, state_change=45))
        self.assertEqual(f.quality["windows"]["by_event_channel"], dict(degraded=1, observed=21, off=4))
        self.assertEqual(f.quality["exclusions"]["frames_outside_runs"], 8)
        self.assertEqual(f.quality["missing_values"]["nearby.ally.hp"], {"stale": 2})
        self.assertEqual(f.quality["missing_values"]["self.max_energy"], {"unobserved": 4})
        self.assertEqual(len(f.quality["unresolved_identities"]), 1)
        self.assertEqual(f.quality["unavailable_channels"]["events_off_spans"][0]["map_id"], 42)
        self.assertEqual(len(f.quality["unavailable_channels"]["degraded_event_frames"]), 1)
        self.assertEqual(f.quality["risks"], {"competing_reader": 1})

    def test_exact_local_time_order(self):
        for run in (self.a, self.b):
            windows = self.of("windows.jsonl", run)
            keys = [(w["span"], w["decision_ms"]) for w in windows]
            self.assertEqual(keys, sorted(keys))
            self.assertEqual(len(set(keys)), len(keys))
            for w in windows:
                self.assertLess(w["start_ms"], w["end_ms"])
            actions = self.of("actions.jsonl", run)
            stamps = [(e["available_ms"], e["order"] if e["order"] is not None else 10**6) for e in actions]
            self.assertEqual(stamps, sorted(stamps))
        # Observed events are exactly the source events inside each run, in source order.
        by_source = {s["source"]: s["manifest_sha256"] for s in self.f.manifest["sources"]}
        for run in (self.a, self.b):
            manifest = next(p for p in self.f.paths if p.stem == by_source[run["source"]])
            _, rows = load_session(manifest)
            expected = [(e["t_ms"], e["code"], e["actor"], e["recipient"], r["t_ms"])
                        for r in rows if "row" not in r and run["start_ms"] <= r["t_ms"] <= run["end_ms"]
                        and r["span"] in run["spans"] for e in r["events"]]
            got = [(e["t_ms"], e["code"], e["subject"], e["recipient"], e["available_ms"])
                   for e in self.of("actions.jsonl", run) if e["stage"] == "observed_event"]
            self.assertEqual(got, expected)

    def test_repeatable_output_digests(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            again = syn_run_01.generate(base / "home")
            self.assertEqual([p.read_bytes() for p in again], [p.read_bytes() for p in self.f.paths])
            export.build(again, base / "first")
            export.build(list(reversed(again)), base / "second")
            for name in [*export.OUTPUTS, export.MANIFEST]:
                one = (self.f.out / name).read_bytes()
                self.assertEqual(one, (base / "first" / name).read_bytes(), name)
                self.assertEqual(one, (base / "second" / name).read_bytes(), name)
            manifest = export.verify(base / "first")
            for name, item in manifest["outputs"].items():
                self.assertEqual(sha256((base / "first" / name).read_bytes()).hexdigest(), item["sha256"])
            # A rebuild replaces a previous dataset but never another folder's content.
            export.build(again, base / "first")
            (base / "other").mkdir()
            (base / "other" / "keep.txt").write_text("x")
            with self.assertRaises(DatasetError):
                export.build(again, base / "other")
            (base / "first" / "runs.jsonl").write_bytes(b"{}\n")
            with self.assertRaises(DatasetError):
                export.verify(base / "first")

    def test_missing_segment_fails_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            paths = syn_run_01.generate(base / "home")
            record = json.loads(paths[1].read_bytes())
            (paths[1].parent / (record["segments"][0] + ".gws")).unlink()
            with self.assertRaises(DatasetError) as caught:
                export.build(paths, base / "out")
            self.assertNotIn(str(base), str(caught.exception))
            self.assertFalse((base / "out").exists())
            tampered = base / "tampered.json"
            tampered.write_bytes(paths[0].read_bytes().replace(b'"frames":19', b'"frames":18'))
            with self.assertRaises(DatasetError):
                export.build([tampered], base / "out")
            with self.assertRaises(DatasetError):
                export.build([paths[0], paths[0]], base / "out")
            code = subprocess.run([sys.executable, "-B", str(DATASET / "build.py"), str(paths[1]),
                                   "--out", str(base / "cli")], capture_output=True, text=True).returncode
            self.assertEqual(code, 1)
            self.assertFalse((base / "cli").exists())

    def test_trace_end_is_never_success(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            path = syn_run_01.record_attempt(base / "home", "A", until=8500)
            export.build([path], base / "out")
            (run,) = lines(base / "out", "runs.jsonl")
            self.assertEqual(run["outcome"], "unknown")
            self.assertFalse(run["complete"])
            self.assertEqual(run["termination"], dict(reason="trace_end", t_ms=8500, break_reason="stop"))
            self.assertEqual(run["checkpoints_reached"], ["CP1", "CP2"])

    # Evidence ---------------------------------------------------------------

    def test_no_invented_commands(self):
        evidence = self.f.records["actions.jsonl"]
        self.assertTrue(evidence)
        for e in evidence:
            self.assertIn(e["stage"], ("observed_event", "state_change", "inferred"))
            self.assertIs(e["is_command"], False)
            self.assertNotIn("command", e["type"])
        for w in self.f.records["windows.jsonl"]:
            self.assertEqual(w["commands"], "not_recorded")
        self.assertEqual(self.f.manifest["commands"], "not_recorded")
        self.assertEqual(self.f.quality["evidence"]["commands"], 0)
        by_id = self.evidence()
        inferred = [e for e in evidence if e["stage"] == "inferred"]
        self.assertEqual(len(inferred), 1)
        (guess,) = inferred
        self.assertEqual((guess["type"], guess["value"], guess["t_ms"]), ("possible_skill_start", 13, None))
        self.assertEqual(guess["interval"], [8000, 8500])
        self.assertTrue(guess["basis"])
        self.assertTrue(all(by_id[k]["stage"] == "state_change" for k in guess["basis"]))
        # An observed activation is never doubled by an inference.
        a3 = [w for w in self.of("windows.jsonl", self.a) if w["decision_ms"] == 3000][0]
        self.assertEqual(a3["evidence_counts"]["inferred"], 0)
        self.assertEqual(a3["evidence_counts"]["observed_event"], 1)

    def test_empty_window_is_not_a_wait(self):
        for name in [*export.OUTPUTS, export.MANIFEST]:
            self.assertNotIn(b"wait", (self.f.out / name).read_bytes().lower(), name)
        windows = self.of("windows.jsonl", self.b)
        last = windows[-1]
        self.assertEqual((last["decision_ms"], last["event_channel"]), (9000, "off"))
        self.assertEqual(last["evidence"], [])
        self.assertEqual(last["empty_interval"], "channel_unavailable")
        self.assertTrue(last["repeated_observation"])
        quiet = [w for w in self.of("windows.jsonl", self.a) if not w["evidence"]]
        self.assertEqual([w["empty_interval"] for w in quiet], ["nothing_observed"])
        for w in self.f.records["windows.jsonl"]:
            self.assertEqual(w["empty_interval"] is None, bool(w["evidence"]))

    def test_interruption_kept_and_future_excluded_from_inputs(self):
        by_id = self.evidence()
        windows = {w["decision_ms"]: w for w in self.of("windows.jsonl", self.b)}
        observations = {o["window"]: o for o in self.f.records["observations.jsonl"]}
        start, stop = windows[3000], windows[3500]
        start_events = [by_id[k] for k in start["evidence"] if by_id[k]["stage"] == "observed_event"]
        self.assertEqual([(e["type"], e["t_ms"], e["value"]) for e in start_events], [("skill_activated", 3400, 12)])
        interrupt = [by_id[k] for k in stop["evidence"] if by_id[k]["type"] == "interrupted"]
        self.assertEqual(len(interrupt), 1)
        self.assertEqual((interrupt[0]["t_ms"], interrupt[0]["value"], interrupt[0]["subject"]), (3650, 12, None))
        self.assertIn(interrupt[0]["evidence"], start["future"]["evidence"])
        inputs = observations[start["observation"]]
        self.assertEqual(inputs["decision_ms"], 3000)
        self.assertEqual(inputs["recent_events"], [])
        self.assertIs(inputs["self"]["fields"]["casting"]["value"], False)
        raw = json.dumps(inputs)
        for key in ('"future"', '"evidence"', '"outcome', '"split"', '"interrupted"'):
            self.assertNotIn(key, raw)
        # Target evidence is kept; an unknown health is carried within the freshness limit.
        self.assertIsNotNone(inputs["target"]["track"])
        self.assertEqual(inputs["target"]["fields"]["hp"], dict(value=1.0, age_ms=500, missing=None))
        # The later window sees the activation as past evidence only.
        later = observations[stop["observation"]]
        self.assertEqual([(e["type"], e["age_ms"]) for e in later["recent_events"]], [("skill_activated", 100)])

    def test_equal_time_events_both_kept(self):
        damage = [e for e in self.of("actions.jsonl", self.a) if e["type"] == "damage" and e["t_ms"] == 3700]
        self.assertEqual(len(damage), 2)
        self.assertNotEqual(damage[0]["evidence"], damage[1]["evidence"])
        self.assertEqual([e["order"] for e in damage], [1, 2])
        strip = lambda e: {k: v for k, v in e.items() if k not in ("evidence", "order")}  # noqa: E731
        self.assertEqual(strip(damage[0]), strip(damage[1]))
        tie = [e for e in self.of("actions.jsonl", self.b) if e["t_ms"] == 3650]
        self.assertEqual([e["type"] for e in tie], ["instant_skill_activated", "interrupted"])

    def test_windows_break_at_spans_and_identity_ambiguity(self):
        breaks = [b for b in self.f.quality["window_breaks"] if b["run"] == self.b["run"]]
        self.assertEqual([(b["at_ms"], b["reason"]) for b in breaks], [(5500, "target_identity_ambiguous")])
        (ambiguity,) = self.f.quality["unresolved_identities"]
        self.assertEqual((ambiguity["kind"], ambiguity["model"], ambiguity["involves"]), ("enemy", 6, "target"))
        for run in (self.a, self.b):
            spans = {w["span"] for w in self.of("windows.jsonl", run)}
            for w in self.of("windows.jsonl", run):
                self.assertIn(w["span"], run["spans"])
            self.assertEqual(spans, set(run["spans"]))
        decisions = [w["decision_ms"] for w in self.of("windows.jsonl", self.b)]
        self.assertNotIn(5000, decisions)
        self.assertNotIn(6500, decisions)   # Last frame before the loading break opens no window.
        tracks = {t["track"]: t for t in self.of("tracks.jsonl", self.b)}
        self.assertEqual(tracks[ambiguity["new"]]["ambiguous_with"], [ambiguity["left"]])
        self.assertFalse(any(t["first_is_spawn"] for t in tracks.values()))

    def test_freshness_and_missingness(self):
        observations = {o["decision_ms"]: o for o in self.of("observations.jsonl", self.b)}
        hero = lambda o: [n for n in o["nearby"] if n["kind"] == "ally"][0]["fields"]["hp"]  # noqa: E731
        self.assertEqual(hero(observations[4500]), dict(value=1.0, age_ms=1000, missing=None))
        self.assertEqual(hero(observations[5500])["missing"], "stale")
        self.assertIsNone(hero(observations[5500])["value"])
        self.assertEqual(observations[9000]["self"]["fields"]["energy"], dict(value=0.8, age_ms=1500, missing=None))
        self.assertEqual(observations[9000]["self"]["fields"]["max_energy"]["missing"], "unobserved")
        self.assertEqual(observations[7500]["self"]["fields"]["casting_skill"]["missing"], "not_applicable")
        self.assertFalse(observations[8000]["context"]["recent_events_complete"])
        self.assertEqual(observations[8000]["context"]["event_channel"], "off")
        for o in self.f.records["observations.jsonl"]:
            for item in o["self"]["fields"].values():
                self.assertEqual(item["value"] is None, item["missing"] is not None)

    # Splits, privacy, independence --------------------------------------------

    def test_no_cross_split_duplicate_windows(self):
        windows = self.f.records["windows.jsonl"]
        self.assertEqual(len({w["window"] for w in windows}), len(windows))
        split_of = {r["run"]: r["split"] for r in self.f.records["runs.jsonl"]}
        self.assertEqual(len(set(split_of.values())), 1)   # Retries of one route share a group.
        for w in windows:
            self.assertEqual(w["split"], split_of[w["run"]])
        self.assertTrue(self.f.split["leakage"]["passed"])
        (group,) = self.f.split["groups"]
        self.assertEqual(sorted(group["runs"]), sorted(split_of))

    def test_split_grouping_and_leakage_detection(self):
        f = self.f
        runs_ = [dict(r) for r in f.records["runs.jsonl"]]
        windows = [dict(w) for w in f.records["windows.jsonl"]]
        observations, evidence = f.records["observations.jsonl"], f.records["actions.jsonl"]
        sources = [dict(key=s["source"], record=dict(segments=s["segments"])) for s in f.manifest["sources"]]
        runs_[0]["group"], runs_[1]["group"] = "ROUTE-X", "ROUTE-Y"
        # The first windows of A and B have identical content: near-duplicates join one group.
        _, joined, reasons = splits.assign(runs_, windows, observations, evidence, sources, "salt-0")
        self.assertEqual(len(joined), 1)
        self.assertIn("duplicate_window", reasons)
        windows = [w for w in windows if w["decision_ms"] >= 3000]
        # Without them, two route groups go whole to splits chosen from the salted digest.
        salt = next(f"salt-{i}" for i in range(100)
                    if len(set(splits.assign(runs_, windows, observations, evidence, sources,
                                             f"salt-{i}")[0].values())) == 2)
        first = splits.assign(runs_, windows, observations, evidence, sources, salt)
        self.assertEqual(first, splits.assign(runs_, windows, observations, evidence, sources, salt))
        split_of, groups, _ = first
        self.assertEqual(len(groups), 2)
        for r in runs_:
            r["split"] = split_of[r["run"]]
        for w in windows:
            w["split"] = split_of[w["run"]]
        splits.check_leakage(runs_, windows, observations, evidence, f.records["outcomes.jsonl"])
        # A copied segment joins both runs into one group.
        sources[1]["record"]["segments"] = sources[1]["record"]["segments"] + sources[0]["record"]["segments"]
        _, merged, reasons = splits.assign(runs_, windows, observations, evidence, sources, salt)
        self.assertEqual(len(merged), 1)
        self.assertIn("shared_segment", reasons)
        # A window placed in another split than its run, or a future value in inputs, is refused.
        bad = [dict(w) for w in windows]
        bad[0]["split"] = "test" if bad[0]["split"] != "test" else "train"
        with self.assertRaises(DatasetError):
            splits.check_leakage(runs_, bad, observations, evidence, f.records["outcomes.jsonl"])
        future = json.loads(json.dumps(observations))
        checked = next(o for o in future if o["window"] == windows[0]["observation"])
        checked["self"]["fields"]["hp"]["age_ms"] = -500
        with self.assertRaises(DatasetError):
            splits.check_leakage(runs_, windows, future, evidence, f.records["outcomes.jsonl"])

    def test_privacy_check(self):
        self.assertEqual(self.f.manifest["privacy"], "passed")
        sessions = [json.loads(p.read_bytes())["session"] for p in self.f.paths]
        home = str(self.f.paths[0].parents[3])
        for name in [*export.OUTPUTS, export.MANIFEST]:
            raw = (self.f.out / name).read_bytes()
            for session in sessions:
                self.assertNotIn(session.encode(), raw)
            self.assertNotIn(home.encode(), raw)
            self.assertNotIn(b"Synthetic Hollow", raw)   # Map names are never exported.
            self.assertNotIn(b"name", raw.replace(b"names", b""))
            privacy.check_bytes(raw, privacy.local_literals(), where=name)
        for record in self.f.records["observations.jsonl"][:3]:
            privacy.check_record(record)
        for bad in ({"name": "x"}, {"name_ref": 9}, {"account_id": 1}, {"track": "C:\\Users\\x"},
                    {"track": "a b"}, {"track": "0123456789abcdef0123456789abcdef"}, {"note": "C:/x"},
                    {"t": object()}, {"t": "Rx", "x": "mallory"}):
            with self.assertRaises(DatasetError, msg=str(bad)):
                privacy.check_record(bad, ["mallory"])
        for raw in (b"C:\\Users\\x", b"/home/x", b"\xc3\xa9", b"hello mallory"):
            with self.assertRaises(DatasetError):
                privacy.check_bytes(raw, ["mallory"])
        privacy.check_bytes(b"malloryx is a different token\n", ["mallory"])

    def test_reader_independence(self):
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]);"
                "import gwwb_dataset.export, gwwb_dataset.extract, gwwb_dataset.runs, gwwb_dataset.splits;"
                "gwwb_dataset.reader._store();"
                "print(json.dumps(sorted(sys.modules)))")
        result = subprocess.run([sys.executable, "-B", "-c", code, str(DATASET)], capture_output=True, text=True,
                                check=True)
        modules = json.loads(result.stdout)
        reader_modules = sorted(m for m in modules if m.startswith("gwwb_session_reader."))
        self.assertIn("gwwb_session_reader.world_store", reader_modules)
        for forbidden in ("world_recorder", "world_synthetic", "controller", "view", "rich_reforged",
                          "reforged_events", "writer", "recovery", "world_book"):
            self.assertNotIn("gwwb_session_reader." + forbidden, reader_modules)
        self.assertFalse([m for m in modules if m.startswith(("WorldBuilder", "Py4GW", "PyImGui", "syn_run_01"))])
        self.assertNotIn("gwwb_world", modules)


class OutcomeRuleTest(unittest.TestCase):
    """Outcome rules on hand-made decoded rows (no recorder involved)."""

    @staticmethod
    def rows(plan):
        """plan: list of (map_id, [(t, dead, x, quests)], break_reason)."""
        rows, ident = [], 1
        no_risk = dict(array_full=False, competing_reader=False, possibly_full=False, unsupported=False)
        for index, (map_id, frames, reason) in enumerate(plan, 1):
            rows.append(dict(row="span", t_ms=frames[0][0], span=index, map_id=map_id, instance_ms=None,
                             interval_ms=500, capabilities=dict(events="cooperative", kinds=["self"],
                                                                party_roles=False,
                                                                compass=dict(radius=None, status=None))))
            for t, dead, x, quests in frames:
                track = dict(id=ident, kind="self", model=1, revision=1, checked_ms=frames[0][0], profile={},
                             state=dict(x=x, y=0.0, dead=dead))
                rows.append(dict(t_ms=t, span=index, map_id=map_id, instance_ms=None, tracks=[track], left=[],
                                 events=[], interactions=[], quests=quests, risks=no_risk))
            ident += 1
            if reason:
                rows.append(dict(row="break", t_ms=frames[-1][0] + 500, span=index, reason=reason))
        return rows

    def outcome(self, plan):
        found = runs.detect_runs(self.rows(plan), runs.check_route(runs.SYN_ROUTE_01))
        return [(r.outcome, r.complete, r.termination["reason"]) for r in found]

    def test_rules(self):
        outpost = (30, [(0, False, 0.0, [])], "loading")
        died = (41, [(1000, False, 0.0, []), (1500, True, 0.0, [])], "loading")
        self.assertEqual(self.outcome([outpost, died, (30, [(2500, False, 0.0, [])], "stop")]),
                         [("failure", True, "exit_map")])
        self.assertEqual(self.outcome([outpost, died]), [("unknown", False, "trace_end")])
        recovered = (41, [(1000, True, 0.0, []), (1500, False, 0.0, [])], "loading")
        self.assertEqual(self.outcome([outpost, recovered, (30, [(2500, False, 0.0, [])], "stop")]),
                         [("abandoned", True, "exit_map")])
        done = (41, [(1000, False, 0.0, []), (1500, False, 0.0, [dict(t_ms=1400, quest=7001, state="completed")])],
                "stop")
        self.assertEqual(self.outcome([outpost, done]), [("success", True, "objective_completed")])
        self.assertEqual(self.outcome([(41, [(0, False, 0.0, [])], "stop")]), [("unknown", False, "trace_end")])
        elsewhere = (55, [(2500, False, 0.0, [])], "stop")
        self.assertEqual(self.outcome([outpost, died, elsewhere]), [("failure", True, "left_route")])
        with self.assertRaises(DatasetError):
            runs.check_route(dict(runs.SYN_ROUTE_01, exit_maps=[41]))


if __name__ == "__main__":
    unittest.main()
