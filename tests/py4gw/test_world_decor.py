"""SYN-DECOR-01 and SYN-CONTEXT-01. Map decor snapshots and festival map context.

Synthetic data only: invented map ids, props and names.
"""
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
from WorldBuilder.gwwb_world import world_context, world_props  # noqa: E402
from WorldBuilder.gwwb_world.world_recorder import WorldRecorder  # noqa: E402
from WorldBuilder.gwwb_world.world_store import load_session  # noqa: E402
from WorldBuilder.gwwb_world.world_synthetic import SyntheticWorld  # noqa: E402


class Clock:
    def __init__(self):
        self.ms = 0

    def seconds(self):
        return self.ms / 1000

    def elapsed(self):
        return self.ms


class FakeMap:
    def __init__(self, props=None, error=False):
        self.props, self.error, self.calls = props, error, 0

    def GetProps(self):
        self.calls += 1
        if self.error:
            raise RuntimeError("host")
        return self.props


class Vec:
    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z


class Prop:
    def __init__(self, index, x, model, interactive=0):
        self.prop_index = index
        self.position = Vec(x, 2.0, -3.5)
        self.rotation_angle = 1.25
        self.model_file_id = model
        self.interactive_model_ptr = interactive
        self.appearance_bitmap = 7
        self.animation_bits = 0


class FakeContext:
    def __init__(self, props):
        self._props = props

    def get_context(self):
        holder = type("Ctx", (), {})()
        holder.props = type("Props", (), {"props": self._props})()
        return holder


class DecorWorld(SyntheticWorld):
    """The synthetic world plus a decor reader, as ReforgedWorld offers in game."""

    def __init__(self, clock, reader, utc=None):
        super().__init__(clock)
        self.map_props = reader
        if utc is not None:
            self.utc_now = utc


# 1 March 2027 12:00 UTC: outside every declared event window (SYN-SEASON-01 baseline).
BASELINE_UTC = 1803902400.0


def run(home, reader, until=8000, step=500, utc=None):
    clock = Clock()
    recorder = WorldRecorder(DecorWorld(clock.elapsed, reader, utc), home, clock=clock.seconds)
    recorder.start()
    while clock.ms < until:
        clock.ms += step
        recorder.tick()
    recorder.stop()
    while recorder.saving is not None:
        recorder.saving.result(timeout=10)
        recorder.tick()
    return recorder


class ReaderTests(unittest.TestCase):
    def test_native_rows_keep_unknown_as_null(self):
        status, rows = world_props.read_native(FakeMap([(5, 1.0, math.nan, 3, True, 2), (6, 0.0, 0.0, 0.0, None, -1)]))
        self.assertEqual(status, "ok")
        self.assertEqual(rows[0], dict(prop_id=5, x=1.0, y=None, z=3.0, interactive=True, rec_count=2))
        self.assertEqual(rows[1]["interactive"], None)
        self.assertEqual(rows[1]["rec_count"], None)
        self.assertEqual(rows[1]["x"], 0.0)  # A real zero stays zero.

    def test_missing_failing_and_empty_are_distinct(self):
        self.assertEqual(world_props.read_native(object()), ("unsupported", []))
        self.assertEqual(world_props.read_native(FakeMap(error=True)), ("error", []))
        self.assertEqual(world_props.read_native(FakeMap([])), ("ok", []))
        self.assertEqual(world_props.read_native(FakeMap([(1, 2)])), ("error", []))
        self.assertEqual(world_props.read_context(object()), ("unsupported", []))

    def test_context_rows_and_file_id_helper(self):
        status, rows = world_props.read_context(FakeContext([Prop(0, 10.0, 99, 1), Prop(1, 11.0, 98)]),
                                                file_id=lambda prop: 4000 + prop.prop_index if prop.prop_index else 0)
        self.assertEqual(status, "ok")
        self.assertEqual(rows[0]["file_id"], None)  # The helper's 0 means unknown.
        self.assertEqual(rows[1]["file_id"], 4001)
        self.assertTrue(rows[0]["interactive"])
        self.assertEqual(rows[1]["model_file_id"], 98)

    def test_cap_is_reported_as_truncated(self):
        many = [(i, 0.0, 0.0, 0.0, False, 0) for i in range(world_props.MAX_PROPS + 3)]
        status, rows = world_props.read_native(FakeMap(many))
        self.assertEqual(status, "truncated")
        self.assertEqual(len(rows), world_props.MAX_PROPS)


class RecorderDecorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def test_one_snapshot_per_map_linked_to_the_session(self):
        fake = FakeMap([(1, 1.0, 2.0, 3.0, False, 0), (2, 4.0, 5.0, 6.0, True, 1)])
        reader = world_props.HostProps(fake, None)
        recorder = run(self.home, reader)
        state = recorder.state()
        root = self.home / "sessions" / "synthetic"
        snapshots = [world_props.load(path) for path in world_props.list_snapshots(root)]
        record, rows = load_session(recorder.last_saved["path"])
        maps = [row["map_id"] for row in rows if row.get("row") == "span"]
        self.assertGreaterEqual(len(maps), 2)  # The synthetic route changes map.
        self.assertEqual(sorted(s["map_id"] for s in snapshots), sorted(set(maps)))
        self.assertEqual(fake.calls, len(set(maps)))
        for snap in snapshots:
            self.assertEqual(snap["session"], record["session"])
            self.assertEqual(snap["native"], dict(status="ok", count=2, props=world_props.read_native(fake)[1]))
            self.assertEqual(snap["context"]["status"], "unsupported")
        self.assertEqual(state["decor_maps"], len(set(maps)))
        self.assertEqual(state["decor_failed"], 0)
        recorder.close()

    def test_failing_reader_never_stops_the_recording(self):
        def broken():
            raise RuntimeError("host")
        recorder = run(self.home, broken)
        self.assertEqual(recorder.last_saved["status"], "complete")
        self.assertGreaterEqual(recorder.state()["decor_failed"], 1)
        self.assertEqual(world_props.list_snapshots(self.home / "sessions" / "synthetic"), [])
        recorder.close()

    def test_snapshot_name_is_its_hash_and_tamper_is_refused(self):
        data = world_props.snapshot(9819, source="synthetic", session="a" * 32, span=1, t_ms=0,
                                    parts=dict(native=("ok", []), context=("error", []), read_ms=1.5))
        path = world_props.write(self.home, data)
        self.assertEqual(path.stem, sha256(data).hexdigest())
        self.assertEqual(world_props.write(self.home, data), path)  # Idempotent.
        self.assertEqual(world_props.load(path)["context"], dict(status="error", count=0, props=[]))
        path.chmod(0o600)
        path.write_bytes(data.replace(b'"span":1', b'"span":2'))
        with self.assertRaises(ValueError):
            world_props.load(path)

    def test_invalid_snapshot_input_is_refused(self):
        with self.assertRaises(ValueError):
            world_props.snapshot(0, source="synthetic", session="s", span=1, t_ms=0, parts={})
        with self.assertRaises(ValueError):
            world_props.snapshot(5, source="synthetic", session="s", span=1, t_ms=0,
                                 parts=dict(native=("maybe", [])))


NAMES = {100: "Harbour Town", 900: "Harbour Town - Wintersday", 901: "Harbours Town - Halloween",
         200: "Old Fort", 902: "Old Fort (Festival of Lights)", 300: "Market", 903: "Market"}


class ContextTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.doc = world_context.from_host({900: 100, 901: 100, 902: 200, 903: 300, 5: 5, "x": 1},
                                           NAMES.get)

    def test_labels_come_from_host_names_only(self):
        events = {item["map_id"]: item["event"] for item in self.doc["variants"]}
        self.assertEqual(events, {900: "Wintersday", 901: "Halloween", 902: "Festival of Lights", 903: None})

    def test_classification(self):
        self.assertEqual(world_context.classify(900, self.doc),
                         dict(kind="event", event="Wintersday", base_map_id=100, basis="host_map_variant"))
        self.assertEqual(world_context.classify(903, self.doc)["event"], None)
        self.assertEqual(world_context.classify(100, self.doc),
                         dict(kind="regular", event=None, base_map_id=100, basis="host_map_variant"))
        self.assertEqual(world_context.classify(777, self.doc)["basis"], "no_known_variant")
        self.assertEqual(world_context.classify(None, self.doc)["kind"], "unknown")
        # Without the host table nothing is assumed regular.
        self.assertEqual(world_context.classify(900, None),
                         dict(kind="unknown", event=None, base_map_id=None, basis="no_table"))

    def test_save_load_roundtrip_and_damage(self):
        self.assertIsNone(world_context.load(self.home))
        world_context.save(self.home, self.doc)
        self.assertEqual(world_context.load(self.home), self.doc)
        path = self.home / world_context.FILE
        before = path.stat().st_mtime_ns
        world_context.save(self.home, self.doc)  # Unchanged: not rewritten.
        self.assertEqual(path.stat().st_mtime_ns, before)
        path.write_text('{"format":"gwwb-map-variants","version":1,"source":"py4gw-reforged","variants":[]}')
        self.assertIsNone(world_context.load(self.home))
        bad = json.loads(world_context.encode(self.doc))
        bad["variants"][0]["map_id"] = bad["variants"][0]["base_map_id"]
        with self.assertRaises(ValueError):
            world_context.validate(bad)

    def test_refresh_outside_the_host_changes_nothing(self):
        self.assertFalse(world_context.refresh_from_host(self.home, NAMES.get))
        self.assertFalse((self.home / world_context.FILE).exists())

    def test_empty_table_is_refused(self):
        with self.assertRaises(ValueError):
            world_context.from_host({}, NAMES.get)
        with self.assertRaises(ValueError):
            world_context.from_host(None, NAMES.get)


class PopulationTests(unittest.TestCase):
    """SYN-SEASON-01: the synthetic route's first map plays a festival variant of its second."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        import population_report
        self.report = population_report
        reader = world_props.HostProps(FakeMap([(1, 0.0, 0.0, 0.0, False, 0)]), None)
        self.recorder = run(self.home, reader, utc=lambda: BASELINE_UTC)
        self.recorder.close()
        self.root = self.home / "sessions" / "synthetic"
        self.paths = population_report._manifests(self.root)

    def places(self, variants):
        report = self.report.build(self.paths, variants, decor_root=self.root)
        return report, {p["base_map_id"]: p for p in report["places"]}

    def test_festival_observations_stay_out_of_the_regular_baseline(self):
        variants = world_context.from_host({7: 8}, {7: "Square - Wintersday", 8: "Square"}.get)
        report, places = self.places(variants)
        self.assertEqual(list(places), [8])
        contexts = {c["context"]["kind"]: c for c in places[8]["contexts"]}
        self.assertEqual(set(contexts), {"event", "regular"})
        event, regular = contexts["event"], contexts["regular"]
        self.assertEqual(event["context"]["event"], "Wintersday")
        self.assertEqual(event["map_ids"], [7])
        self.assertEqual(regular["map_ids"], [8])
        self.assertFalse(event["in_regular_baseline"])
        self.assertTrue(regular["in_regular_baseline"])
        self.assertEqual(event["sessions"], 1)
        self.assertGreater(event["frames"], 0)
        self.assertGreater(regular["frames"], 0)
        self.assertEqual(len(event["decor"]), 1)
        self.assertEqual(len(regular["decor"]), 1)
        # Inference, labelled as such: models of the event map not seen on the regular map.
        self.assertIn("basis", event["not_seen_in_regular"])
        self.assertIsInstance(event["not_seen_in_regular"]["models"], list)
        self.assertNotIn("not_seen_in_regular", regular)
        lines = self.report.summary_lines(report)
        self.assertTrue(any("event Wintersday" in line and "kept out of the regular baseline" in line
                            for line in lines))
        for line in lines:
            line.encode("ascii")

    def test_decor_snapshots_of_one_place_are_never_added_up(self):
        label = self.report._decor_label
        snap = dict(map_id=7, native=425, native_status="ok", context=425, context_status="ok")
        self.assertEqual(label([snap, dict(snap)]), "decor props 425 (largest of 2 snapshots)")
        self.assertEqual(label([dict(snap, context=None, native=12)]), "decor props 12 (largest of 1 snapshot)")
        self.assertEqual(label([dict(snap, context=0, native=9)]), "decor props 0 (largest of 1 snapshot)")
        self.assertEqual(label([]), "decor unknown (no snapshot)")
        self.assertEqual(label([dict(snap, context=None, native=None)]), "decor unreadable (1 snapshots)")

    def test_without_the_table_nothing_is_called_regular(self):
        report, places = self.places(None)
        self.assertEqual(report["variants_table"], "absent")
        kinds = {c["context"]["kind"] for p in places.values() for c in p["contexts"]}
        self.assertEqual(kinds, {"unknown"})
        self.assertFalse(any(c["in_regular_baseline"] for p in places.values() for c in p["contexts"]))

    def test_cli_writes_private_report_and_prints_counts_only(self):
        import contextlib
        import io
        world_context.save(self.home, world_context.from_host({7: 8}, {7: "Square - Wintersday", 8: "Square"}.get))
        out = self.home / "report.json"
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = self.report.main(["--home", str(self.home), "--out", str(out), *map(str, self.paths)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.read_text())["format"], "gwwb-population")
        printed = buffer.getvalue()
        self.assertNotIn(str(self.home), printed)
        self.assertNotIn("model", printed.replace("models", ""))

    def test_damaged_session_is_skipped_not_fatal(self):
        bad = self.root / "saved" / ("0" * 64 + ".json")
        bad.write_text("{}")
        report = self.report.build(self.paths + [bad], None)
        self.assertEqual(report["skipped_inputs"], 1)


if __name__ == "__main__":
    unittest.main()
