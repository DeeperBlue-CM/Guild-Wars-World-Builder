"""SYN-COVERAGE-LOCAL-01. Widget-side coverage map built from a local sessions folder.

Synthetic sessions only, recorded in a temporary home by the SYN-WORLD-01 world.
"""
import contextlib
from hashlib import sha256
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "WorldBuilder"))
import coverage_map  # noqa: E402
import world_demo  # noqa: E402
from WorldBuilder.gwwb_world import exploration as ex  # noqa: E402
from WorldBuilder.gwwb_world import world_coverage as wc  # noqa: E402
from WorldBuilder.gwwb_world.world_recorder import WorldRecorder  # noqa: E402
from WorldBuilder.gwwb_world.world_store import recover  # noqa: E402
from WorldBuilder.gwwb_world.world_synthetic import SyntheticWorld  # noqa: E402

SOURCE = "synthetic"
VARIANTS = dict(format="gwwb-map-variants", version=1, source="py4gw-reforged",
                variants=[dict(map_id=8, base_map_id=7, event="Wintersday")])


class Clock:
    def __init__(self):
        self.ms = 0

    def seconds(self):
        return self.ms / 1000

    def elapsed(self):
        return self.ms


def report_of(path):
    html = Path(path).read_text(encoding="utf-8")
    return json.loads(html.split('id="data">', 1)[1].split("</script>", 1)[0])


def snapshot(root):
    return {str(p.relative_to(root)): (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in sorted(Path(root).rglob("*")) if p.is_file()}


def crash(home):
    """Record a few frames, never seal them, then recover a partial session."""
    clock = Clock()
    recorder = WorldRecorder(SyntheticWorld(clock.elapsed), home, clock=clock.seconds)
    recorder.start()
    for t in (500, 1000, 1500):
        clock.ms = t
        recorder.tick()
    recorder.writer.barrier()
    recorder.journal.close()
    recorder.pool.shutdown(wait=True)
    recorder._guard.close()
    recover(Path(home) / "sessions" / SOURCE, SOURCE)


class LocalMapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.temp.name) / "home"
        cls.first = Path(world_demo.record(cls.home))
        cls.second = Path(world_demo.record(cls.home, until=3000))
        crash(cls.home)
        cls.root = cls.home / "sessions" / SOURCE
        cls.partial, = (cls.root / "partial").glob("*.json")
        # One damaged manifest named like a digest, and files that are never read.
        (cls.root / "saved" / ("e" * 64 + ".json")).write_bytes(b'{"format":"gwwb-session"}')
        (cls.root / "saved" / "notes.json").write_text("{}", encoding="utf-8")
        (cls.root / "saved" / ("f" * 64 + ".json.tmp")).write_bytes(b"x")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)

    def test_saved_and_partial_sessions_with_one_damaged_manifest(self):
        before = snapshot(self.root)
        result = wc.build_local_map(self.root, self.out / "map")
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(result["state"], "ok")
        self.assertEqual((result["sessions"], result["skipped"], result["omitted"]), (3, 1, 0))
        self.assertEqual(result["html"], self.out / "map" / "coverage-map.html")
        self.assertEqual(result["summary"], self.out / "map" / "coverage-summary.json")
        self.assertEqual(sorted(p.name for p in (self.out / "map").iterdir()),
                         ["coverage-map.html", "coverage-summary.json"])
        summary = ex.load_summary(result["summary"].read_bytes())
        self.assertEqual({c["digest"]: c["status"] for c in summary["contributions"]},
                         {self.first.stem: "complete", self.second.stem: "complete",
                          self.partial.stem: "partial"})
        report = report_of(result["html"])
        self.assertEqual(report["state"], "ok")
        self.assertEqual(report["partial"], 1)
        self.assertEqual(result["scopes"], len(report["scopes"]))
        self.assertEqual([(s["map_id"], s["plane"]) for s in report["scopes"]], [(7, 0), (8, 0)])
        self.assertTrue(all(s["context"] is None for s in report["scopes"]))
        self.assertTrue(all(s["paths"] for s in report["scopes"]))
        html = result["html"].read_text(encoding="utf-8")
        self.assertIn("Private by default", html)
        self.assertNotRegex(html, r"<script[^>]+src|<link[^>]+href|https?://")
        self.assertNotIn(str(self.out), html)
        self.assertNotIn(str(self.home), html)

    def test_same_bytes_as_the_cli_and_on_every_run(self):
        one = wc.build_local_map(self.root, self.out / "one")
        two = wc.build_local_map(self.root, self.out / "two")
        for name in ("html", "summary"):
            self.assertEqual(one[name].read_bytes(), two[name].read_bytes())
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = coverage_map.main([str(self.partial), str(self.second), str(self.first), "--allow-partial",
                                      "--summary", str(self.out / "cli.json"), "--html", str(self.out / "cli.html")])
        self.assertEqual(code, 0)
        self.assertEqual((self.out / "cli.html").read_bytes(), one["html"].read_bytes())
        self.assertEqual((self.out / "cli.json").read_bytes(), one["summary"].read_bytes())

    def test_empty_or_missing_folder_writes_the_empty_page(self):
        for root in (self.out / "missing", self.out / "bare"):
            if root.name == "bare":
                (root / "saved").mkdir(parents=True)
                (root / "partial").mkdir()
            result = wc.build_local_map(root, self.out / ("map-" + root.name))
            self.assertEqual((result["state"], result["sessions"], result["skipped"], result["scopes"]),
                             ("empty", 0, 0, 0))
            self.assertEqual(report_of(result["html"])["state"], "empty")
            self.assertEqual(ex.load_summary(result["summary"].read_bytes())["contributions"], [])
        only_bad = self.out / "bad"
        (only_bad / "saved").mkdir(parents=True)
        (only_bad / "saved" / ("e" * 64 + ".json")).write_bytes(b"\xff")
        result = wc.build_local_map(only_bad, self.out / "map-bad")
        self.assertEqual((result["state"], result["sessions"], result["skipped"]), ("empty", 0, 1))

    def test_limit_reads_saved_sessions_first_in_name_order(self):
        root = self.out / "copy"
        shutil.copytree(self.root, root)
        (root / "saved" / ("e" * 64 + ".json")).unlink()
        result = wc.build_local_map(root, self.out / "map", max_sessions=1)
        self.assertEqual((result["sessions"], result["skipped"], result["omitted"]), (1, 0, 2))
        first = min(self.first.stem, self.second.stem)
        summary = ex.load_summary(result["summary"].read_bytes())
        self.assertEqual([c["digest"] for c in summary["contributions"]], [first])

    def test_partial_copy_of_a_saved_session_counts_once(self):
        root = self.out / "copy"
        shutil.copytree(self.root, root)
        for path in (root / "saved").glob("*.gws"):
            shutil.copy(path, root / "partial" / path.name)
        shutil.copy(root / "saved" / self.first.name, root / "partial" / self.first.name)
        result = wc.build_local_map(root, self.out / "map")
        self.assertEqual((result["sessions"], result["skipped"], result["omitted"]), (3, 1, 1))
        summary = ex.load_summary(result["summary"].read_bytes())
        self.assertEqual(len(summary["contributions"]), 3)

    def test_context_labels_event_variants_without_merging_scopes(self):
        result = wc.build_local_map(self.root, self.out / "map", context_of=wc.context_from_variants(VARIANTS))
        scopes = {s["map_id"]: s for s in report_of(result["html"])["scopes"]}
        self.assertEqual(scopes[8]["context"], dict(kind="event", event="Wintersday", base_map_id=7,
                                                    basis="host_map_variant"))
        self.assertEqual(scopes[7]["context"], dict(kind="regular", event=None, base_map_id=None,
                                                    basis="host_map_variant"))
        self.assertEqual(len(scopes), 2)
        plain = report_of(wc.build_local_map(self.root, self.out / "plain")["html"])
        for scope in plain["scopes"]:
            labelled = dict(scopes[scope["map_id"]], context=None)
            self.assertEqual(labelled, scope)

    def test_malformed_context_is_dropped(self):
        def broken(value):
            return lambda map_id: value

        def raising(map_id):
            raise RuntimeError("lookup failed")

        bad = [broken(None), broken("event"), broken(dict(kind="season")), broken(dict(kind="event")),
               broken(dict(kind="event", basis="x", event="W" * 65)),
               broken(dict(kind="event", basis="x", event="Winter\nday")),
               broken(dict(kind="regular", basis="x", event="Wintersday")),
               broken(dict(kind="event", basis="x", base_map_id=True)),
               broken(dict(kind="event", basis="x", base_map_id=0)),
               broken(dict(kind="event", basis="x", extra=1)), raising]
        for context_of in bad:
            result = wc.build_local_map(self.root, self.out / "map", context_of=context_of)
            self.assertEqual(result["state"], "ok")
            self.assertTrue(all(s["context"] is None for s in report_of(result["html"])["scopes"]))
        same = wc.build_local_map(self.root, self.out / "same",
                                  context_of=broken(dict(kind="event", basis="x", base_map_id=8)))
        scopes = {s["map_id"]: s["context"] for s in report_of(same["html"])["scopes"]}
        self.assertEqual(scopes[8], None)
        self.assertEqual(scopes[7], dict(kind="event", event=None, base_map_id=8, basis="x"))
        own = wc.build_local_map(self.root, self.out / "own",
                                 context_of=broken(dict(kind="regular", basis="x", base_map_id=7)))
        scopes = {s["map_id"]: s["context"] for s in report_of(own["html"])["scopes"]}
        self.assertEqual(scopes[7], dict(kind="regular", event=None, base_map_id=None, basis="x"))
        self.assertIsNone(scopes[8])  # A regular map never names another map as its base.
        unknown = wc.build_local_map(self.root, self.out / "unknown",
                                     context_of=broken(dict(kind="unknown", basis="not_listed")))
        self.assertEqual({s["context"]["kind"] for s in report_of(unknown["html"])["scopes"]}, {"unknown"})

    def test_pathing_file_or_masks_and_unreadable_pathing(self):
        pathing = self.out / "pathing.json"
        pathing.write_text(json.dumps(dict(format="gwwb-pathing", version=1, maps=[dict(
            map_id=7, plane_map=[[0, 0]], planes=[dict(zplane=0, trapezoids=[dict(
                XTL=-1500, XTR=1500, YT=800, XBL=-1700, XBR=1700, YB=-800)])])])), encoding="utf-8")
        for value in (pathing, str(pathing), wc.read_pathing(pathing)):
            result = wc.build_local_map(self.root, self.out / "map", pathing=value)
            self.assertTrue(result["pathing"])
            scopes = {s["map_id"]: s["coverage"]["status"] for s in report_of(result["html"])["scopes"]}
            self.assertEqual(scopes, {7: "measured", 8: "unknown"})
        for value in (self.out / "missing.json", self.root / "saved" / "notes.json", ["not", "masks"]):
            result = wc.build_local_map(self.root, self.out / "map", pathing=value)
            self.assertEqual(result["state"], "ok")
            self.assertFalse(result["pathing"])

    def test_write_failure_raises_a_constant_message(self):
        blocker = self.out / "blocker"
        blocker.write_text("not a folder", encoding="utf-8")
        before = snapshot(self.root)
        for target in (blocker, blocker / "inside"):
            with self.assertRaises(ValueError) as caught:
                wc.build_local_map(self.root, target)
            self.assertEqual(str(caught.exception), wc.ERRORS["output"])
        self.assertEqual(blocker.read_text(encoding="utf-8"), "not a folder")
        self.assertEqual(snapshot(self.root), before)


class VariantTests(unittest.TestCase):
    def test_context_from_variants(self):
        context_of = wc.context_from_variants(dict(VARIANTS, variants=[
            dict(map_id=9819, base_map_id=9449, event="Wintersday"), dict(map_id=900, base_map_id=9449, event=None)]))
        self.assertEqual(context_of(9819), dict(kind="event", event="Wintersday", base_map_id=9449,
                                               basis="host_map_variant"))
        self.assertEqual(context_of(900)["event"], None)
        self.assertEqual(context_of(9449), dict(kind="regular", event=None, base_map_id=9449,
                                               basis="host_map_variant"))
        self.assertEqual(context_of(16), dict(kind="regular", event=None, base_map_id=16,
                                              basis="no_known_variant"))
        self.assertIsNone(context_of(None))
        self.assertEqual(wc.clean_context(context_of(9819), 9819), context_of(9819))
        for value in (9449, 16):
            self.assertEqual(wc.clean_context(context_of(value), value), dict(context_of(value), base_map_id=None))

    def test_widget_variant_file_is_the_cli_format(self):
        from WorldBuilder.gwwb_world import world_context
        document = world_context.from_host({8: 7}, {7: "Square", 8: "Square - Wintersday"}.get)
        context_of = wc.context_from_variants(json.loads(world_context.encode(document)))
        self.assertEqual(context_of(8)["event"], "Wintersday")
        self.assertEqual(wc.clean_context(context_of(7), 7)["kind"], "regular")
        self.assertEqual(wc.clean_context(context_of(5), 5)["basis"], "no_known_variant")

    def test_invalid_variant_documents_raise(self):
        good = dict(map_id=9819, base_map_id=9449, event="Wintersday")
        cases = [None, [], dict(VARIANTS, format="other"), dict(VARIANTS, version=2), dict(VARIANTS, extra=1),
                 dict(VARIANTS, variants={}), dict(VARIANTS, variants=[good, good]),
                 dict(VARIANTS, variants=[dict(good, map_id=True)]), dict(VARIANTS, variants=[dict(good, map_id=0)]),
                 dict(VARIANTS, variants=[dict(good, base_map_id=9819)]),
                 dict(VARIANTS, variants=[dict(good, base_map_id="9449")]),
                 dict(VARIANTS, variants=[dict(good, event="W" * 65)]),
                 dict(VARIANTS, variants=[dict(good, event="")]),
                 dict(VARIANTS, variants=[dict(good, event="Winter\tday")]),
                 dict(VARIANTS, variants=[dict(good, note="x")]),
                 dict(VARIANTS, variants=[{"map_id": 9819, "event": None}])]
        for document in cases:
            with self.assertRaises(ValueError):
                wc.context_from_variants(document)

    def test_cli_context_file(self):
        with tempfile.TemporaryDirectory() as name:
            home = Path(name)
            manifest = Path(world_demo.record(home / "home"))
            variants = home / "variants.json"
            variants.write_text(json.dumps(VARIANTS), encoding="utf-8")
            out = home / "out"

            def run(*args):
                stderr = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
                    code = coverage_map.main([str(a) for a in args])
                return code, stderr.getvalue()

            code, _ = run(manifest, "--context-file", variants, "--summary", out / "s.json", "--html", out / "c.html")
            self.assertEqual(code, 0)
            contexts = {s["map_id"]: s["context"]["kind"] for s in report_of(out / "c.html")["scopes"]}
            self.assertEqual(contexts, {7: "regular", 8: "event"})
            probe = home / "probe.json"
            probe.write_text(json.dumps(dict(VARIANTS, note="SYNTHETIC_ECHO_PROBE")), encoding="utf-8")
            for bad in (probe, home / "missing.json"):
                code, stderr = run(manifest, "--context-file", bad, "--summary", out / "bad.json",
                                   "--html", out / "bad.html")
                self.assertEqual(code, 2)
                self.assertEqual(stderr.strip(), coverage_map.ERRORS["context"])
                self.assertFalse((out / "bad.json").exists())
                page = (out / "bad.html").read_text(encoding="utf-8")
                self.assertIn('"state":"error"', page)
                self.assertNotIn("SYNTHETIC_ECHO_PROBE", page + stderr)


if __name__ == "__main__":
    unittest.main()
