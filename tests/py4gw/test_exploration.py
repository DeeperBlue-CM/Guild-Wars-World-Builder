"""SYN-EXPLORE-01. Exploration mask, coverage summary and offline merge on fixed geometry."""
import contextlib
import io
import json
import math
from pathlib import Path
import random
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "WorldBuilder"))
import coverage_map  # noqa: E402
import world_demo  # noqa: E402
from WorldBuilder.gwwb_world import exploration as ex  # noqa: E402
from WorldBuilder.gwwb_world.world_recorder import WorldRecorder  # noqa: E402
from WorldBuilder.gwwb_world.world_store import load_session, recover  # noqa: E402
from WorldBuilder.gwwb_world.world_synthetic import SyntheticWorld  # noqa: E402

NO_RISK = dict(array_full=False, competing_reader=False, possibly_full=False, unsupported=False)
DIGEST_A, DIGEST_B, DIGEST_C = "a" * 64, "b" * 64, "c" * 64
FORBIDDEN = {"t_ms", "id", "name", "name_ref", "native", "model", "session", "track", "tracks", "instance_ms",
             "start_ms", "end_ms", "x", "y", "z", "paths", "profile", "state", "events", "path", "time"}


def span(n, t=0, *, map_id=7, radius=None, status=None, interval=500):
    caps = dict(compass=dict(radius=radius, status=status), events="off", kinds=["enemy", "gadget", "self"],
                party_roles=False)
    return dict(row="span", t_ms=t, span=n, map_id=map_id, instance_ms=None, interval_ms=interval, capabilities=caps)


def brk(n, t, reason):
    return dict(row="break", t_ms=t, span=n, reason=reason)


def me(x, y, plane=0, ident=1):
    return dict(id=ident, kind="self", model=None, revision=1, checked_ms=0, profile={},
                state=dict(x=x, y=y, plane=plane))


def other(kind, x, y, plane=0, ident=50):
    return dict(id=ident, kind=kind, model=None, revision=1, checked_ms=0, profile={},
                state=dict(x=x, y=y, plane=plane))


def frame(n, t, *tracks, map_id=7, risks=None):
    return dict(t_ms=t, span=n, map_id=map_id, instance_ms=None, tracks=list(tracks), left=[], events=[],
                interactions=[], quests=[], risks=dict(NO_RISK, **(risks or {})))


def contribution(rows, ref=DIGEST_A, status="complete"):
    scopes, _ = ex.scan_session(rows)
    return dict(digest=ref, status=status, scopes=scopes)


def summary(rows, ref=DIGEST_A):
    return ex.build_summary([contribution(rows, ref)])


def scope(result, map_id=7, plane=0):
    return next(s for s in result["scopes"] if s["map_id"] == map_id and s["plane"] == plane)


def cells(result, layer, map_id=7, plane=0):
    return {(c["i"], c["j"]) for c in scope(result, map_id, plane)["cells"] if c.get(layer)}


def layers(result, map_id=7, plane=0, **kwargs):
    return next(s for s in ex.scope_layers(result, **kwargs) if s["map_id"] == map_id and s["plane"] == plane)


def keys(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from keys(v)


class Clock:
    def __init__(self):
        self.ms = 0

    def seconds(self):
        return self.ms / 1000

    def elapsed(self):
        return self.ms


class Trapezoid:
    """Duck-typed stand-in for a host pathing trapezoid."""

    def __init__(self, xtl, xtr, yt, xbl, xbr, yb):
        self.XTL, self.XTR, self.YT, self.XBL, self.XBR, self.YB = xtl, xtr, yt, xbl, xbr, yb


class Plane:
    def __init__(self, zplane, trapezoids):
        self.zplane, self.trapezoids = zplane, trapezoids


def square(x0, y0, x1, y1):
    return dict(XTL=x0, XTR=x1, YT=y1, XBL=x0, XBR=x1, YB=y0)


class GridTests(unittest.TestCase):
    def test_negative_coordinates_and_half_open_cells(self):
        grid = ex.DEFAULT_GRID
        self.assertEqual(grid.cell(-0.01, -0.01), (-1, -1))
        self.assertEqual(grid.cell(-256, 0), (-1, 0))
        self.assertEqual(grid.cell(-256.01, 255.99), (-2, 0))
        self.assertEqual(grid.cell(256, 256), (1, 1))
        shifted = ex.Grid(100, (50, -50))
        self.assertEqual(shifted.cell(50, -50), (0, 0))
        self.assertEqual(shifted.cell(49.9, -50.1), (-1, -1))
        # Same cells as the observed-point coverage index for the default grid.
        for x, y in ((-256, 0), (-0.01, 255.99), (900000000, 900000000), (-1e-9, -512)):
            self.assertEqual(grid.cell(x, y), (int(x // 256), int(y // 256)))
        with self.assertRaises(ValueError):
            ex.Grid(0)
        with self.assertRaises(ValueError):
            ex.Grid(256, (math.nan, 0))

    def test_segment_cells_follow_the_line_and_skip_corner_touches(self):
        grid = ex.DEFAULT_GRID
        self.assertEqual(grid.segment((-10, 5), (300, 5)), [(-1, 0), (0, 0), (1, 0)])
        self.assertEqual(grid.segment((300, 5), (-10, 5)), [(1, 0), (0, 0), (-1, 0)])
        self.assertEqual(grid.segment((-128, -128), (128, 128)), [(-1, -1), (0, 0)])
        self.assertEqual(grid.segment((0, 0), (0, -1)), [(0, 0), (0, -1)])
        self.assertEqual(grid.segment((5, 5), (5, 5)), [(0, 0)])
        rng = random.Random(11)
        for _ in range(200):
            a = (rng.uniform(-3000, 3000), rng.uniform(-3000, 3000))
            b = (a[0] + rng.uniform(-900, 900), a[1] + rng.uniform(-900, 900))
            path = grid.segment(a, b)
            self.assertEqual(path[0], grid.cell(*a))
            self.assertEqual(path[-1], grid.cell(*b))
            self.assertEqual(len(path), len(set(path)))
            for p, q in zip(path, path[1:]):
                self.assertLessEqual(max(abs(p[0] - q[0]), abs(p[1] - q[1])), 1)
            dense = {grid.cell(a[0] + (b[0] - a[0]) * k / 4000, a[1] + (b[1] - a[1]) * k / 4000)
                     for k in range(4001)}
            self.assertLessEqual(dense, set(path))

    def test_disk_keeps_only_cells_entirely_inside_the_radius(self):
        grid = ex.DEFAULT_GRID
        for x, y, r in ((10.5, -20.25, 700.0), (-1000.0, 0.0, 5000.0), (0.0, 0.0, 200.0), (128.0, 128.0, 182.0)):
            inside = set(grid.disk(x, y, r))
            self.assertEqual(len(inside), len(grid.disk(x, y, r)))
            span_cells = int(r // 256) + 2
            ci, cj = grid.cell(x, y)
            for i in range(ci - span_cells, ci + span_cells + 1):
                for j in range(cj - span_cells, cj + span_cells + 1):
                    corners = [(i * 256 + a, j * 256 + b) for a in (0, 256) for b in (0, 256)]
                    full = all(math.hypot(px - x, py - y) <= r for px, py in corners)
                    self.assertEqual((i, j) in inside, full, (x, y, r, i, j))
        self.assertEqual(grid.disk(0.0, 0.0, 200.0), [])


class LayerTests(unittest.TestCase):
    def test_plausible_steps_connect_and_teleports_do_not(self):
        rows = [span(1, interval=1000), frame(1, 0, me(0, 0)), frame(1, 1000, me(900, 0)),
                frame(1, 2000, me(5000, 0)), brk(1, 2000, "stop")]
        result = summary(rows)
        self.assertEqual(cells(result, "traversed"), {(0, 0), (1, 0), (2, 0), (3, 0), (19, 0)})
        self.assertEqual(cells(result, "gap"), {(3, 0), (19, 0)})
        dwell = {(c["i"], c["j"]): c["dwell_ms"] for c in scope(result)["cells"] if "dwell_ms" in c}
        self.assertEqual(dwell, {(0, 0): [[0, 1000]]})
        _, paths = ex.scan_session(rows)
        self.assertEqual(paths, {(7, 0): [[[0, 0], [900, 0]], [[5000, 0]]]})

    def test_speed_threshold_is_inclusive(self):
        limit = ex.RULES["max_speed"]
        exact = [span(1, interval=1000), frame(1, 0, me(0.0, 10)), frame(1, 1000, me(limit, 10))]
        above = [span(1, interval=1000), frame(1, 0, me(0.0, 10)), frame(1, 1000, me(limit + 0.5, 10))]
        self.assertEqual(cells(summary(exact), "traversed"), {(0, 0), (1, 0), (2, 0), (3, 0)})
        self.assertEqual(cells(summary(above), "traversed"), {(0, 0), (3, 0)})
        slow = [span(1, interval=100), frame(1, 0, me(0, 0)), frame(1, 400, me(300, 0))]
        self.assertEqual(cells(summary(slow), "gap"), {(0, 0), (1, 0)})

    def test_never_connect_across_breaks_spans_planes_or_tracks(self):
        rows = [span(1), frame(1, 0, me(0, 0)), brk(1, 400, "gap"),
                span(2, 500), frame(2, 500, me(900, 0)), brk(2, 600, "loading"),
                span(3, 1000), frame(3, 1000, me(1300, 0)), brk(3, 1100, "stop")]
        result = summary(rows)
        self.assertEqual(cells(result, "traversed"), {(0, 0), (3, 0), (5, 0)})
        # An unexplained gap flags both sides. A loading screen does not.
        self.assertEqual(cells(result, "gap"), {(0, 0), (3, 0)})
        planes = [span(1), frame(1, 0, me(0, 0, plane=0)), frame(1, 500, me(300, 0, plane=1)),
                  frame(1, 1000, me(310, 0, plane=1, ident=2)), frame(1, 1500, me(600, 0, plane=None)),
                  frame(1, 2000, me(610, 0, plane=None))]
        result = summary(planes)
        self.assertEqual(cells(result, "traversed", plane=0), {(0, 0)})
        self.assertEqual(cells(result, "traversed", plane=1), {(1, 0)})
        self.assertEqual(cells(result, "traversed", plane=None), {(2, 0)})
        self.assertEqual(sum(len(c.get("dwell_ms", [])) for s in result["scopes"] for c in s["cells"]), 0)
        _, paths = ex.scan_session(planes)
        self.assertEqual(paths[(7, None)], [[[600, 0]], [[610, 0]]])

    def test_scopes_keep_planes_apart_and_observation_is_not_traversal(self):
        rows = [span(1), frame(1, 0, me(10, 10), other("enemy", 20, 20, plane=1),
                                other("gadget", -300, 20, plane=None, ident=51),
                                other("enemy", 700, 20, plane=0, ident=52))]
        result = summary(rows)
        self.assertEqual([(s["map_id"], s["plane"]) for s in result["scopes"]], [(7, 0), (7, 1), (7, None)])
        self.assertEqual(cells(result, "traversed"), {(0, 0)})
        self.assertEqual(cells(result, "observed"), {(2, 0)})
        self.assertEqual(cells(result, "traversed", plane=1), set())
        self.assertEqual(scope(result, plane=1)["cells"], [dict(i=0, j=0, observed=dict(enemy=[0]))])
        unknown = layers(result, plane=None)
        self.assertEqual(unknown["needs_revisit"], [[-2, 0, ["plane_unknown"]]])
        self.assertEqual(unknown["coverage"]["reason"], "plane_unknown")
        nowhere = summary([span(1, map_id=None), frame(1, 0, me(10, 10), map_id=None)])
        view = layers(nowhere, map_id=None)
        self.assertEqual(view["needs_revisit"][0][2], ["map_unknown", "low_dwell"])
        self.assertEqual(view["coverage"], dict(status="unknown", reason="map_unknown", percent=None))

    def test_unknown_or_unsupported_compass_range_draws_no_potential(self):
        for radius, status in ((None, None), (100000.0, "declared")):
            result = summary([span(1, radius=radius, status=status), frame(1, 0, me(0, 0))])
            self.assertEqual(cells(result, "potential"), set())
            self.assertEqual(scope(result)["potential"], {"unknown": [0]})
        declared = summary([span(1, radius=600.0, status="declared"), frame(1, 0, me(0, 0))])
        self.assertEqual(scope(declared)["potential"], {"declared": [0]})
        self.assertEqual(len(cells(declared, "potential")), 12)
        reasons = {tuple(r[:2]): r[2] for r in layers(declared)["needs_revisit"]}
        self.assertEqual(reasons[(1, 0)], ["range_unverified"])
        self.assertNotIn((1, 1), cells(declared, "potential"))
        self.assertEqual(reasons[(0, 0)], ["low_dwell"])
        verified = summary([span(1, radius=600.0, status="verified"), frame(1, 0, me(0, 0))])
        self.assertNotIn(["range_unverified"], [r[2] for r in layers(verified)["needs_revisit"]])

    def test_source_risk_and_revisit_confirmation_rule(self):
        risky = [span(1), frame(1, 0, me(0, 0), other("enemy", 600, 0), risks=dict(possibly_full=True)),
                 frame(1, 500, me(100, 0), other("enemy", 600, 0)), brk(1, 600, "stop")]
        result = summary(risky)
        self.assertEqual(cells(result, "source_risk"), {(0, 0), (2, 0)})
        reasons = {tuple(r[:2]): r[2] for r in layers(result)["needs_revisit"]}
        self.assertEqual(reasons, {(0, 0): ["low_dwell", "source_risk"], (2, 0): ["source_risk"]})
        walk = [span(1), frame(1, 0, me(0, 0)), frame(1, 300, me(10, 0)), frame(1, 600, me(20, 0)),
                brk(1, 700, "gap")]
        one = ex.build_summary([contribution(walk, DIGEST_A)])
        self.assertEqual(layers(one)["needs_revisit"], [[0, 0, ["low_dwell", "gap"]]])
        two = ex.build_summary([contribution(walk, DIGEST_A), contribution(walk, DIGEST_B)])
        self.assertEqual(layers(two)["needs_revisit"], [])
        self.assertEqual(scope(two)["counts"]["confirmed"], 1)
        unknown = [span(1), frame(1, 0, me(0, 0, plane=None))]
        both = ex.build_summary([contribution(unknown, DIGEST_A), contribution(unknown, DIGEST_B)])
        self.assertIn("plane_unknown", layers(both, plane=None)["needs_revisit"][0][2])


class MergeTests(unittest.TestCase):
    A = [span(1, radius=600.0, status="declared"), frame(1, 0, me(0, 0)), frame(1, 500, me(300, 0)),
         frame(1, 1000, me(600, 0), other("gadget", 650, 40)), brk(1, 1000, "stop")]
    B = [span(1), frame(1, 0, me(600, 0)), frame(1, 500, me(900, 0)), frame(1, 1000, me(1200, 0)),
         brk(1, 1000, "stop")]

    def test_same_session_twice_adds_zero_cells(self):
        one = summary(self.A)
        raw = ex.summary_bytes(one)
        self.assertEqual(ex.summary_bytes(ex.merge([one, one])), raw)
        self.assertEqual(ex.summary_bytes(ex.merge([raw, one, raw])), raw)
        self.assertEqual(ex.summary_bytes(ex.build_summary([contribution(self.A)] * 2)), raw)
        for view in ex.scope_layers(ex.merge([one, one]), baseline=one):
            self.assertEqual(view["new"], [])
            self.assertEqual(view["counts"]["new"], 0)
        self.assertGreater(layers(one)["counts"]["new"], 0)
        with self.assertRaisesRegex(ValueError, "Conflicting duplicate contribution"):
            ex.merge([one, summary(self.B, DIGEST_A)])

    def test_withdrawal_recomputes_every_aggregate(self):
        a, b = summary(self.A, DIGEST_A), summary(self.B, DIGEST_B)
        both = ex.merge([a, b])
        self.assertEqual([c["digest"] for c in both["contributions"]], [DIGEST_A, DIGEST_B])
        self.assertEqual(ex.merge([b, a]), both)
        shared = next(c for c in scope(both)["cells"] if (c["i"], c["j"]) == (2, 0))
        self.assertEqual(shared["traversed"], [0, 1])
        self.assertEqual(ex.summary_bytes(ex.withdraw(both, [DIGEST_A])), ex.summary_bytes(b))
        self.assertEqual(ex.summary_bytes(ex.withdraw(both, [DIGEST_B])), ex.summary_bytes(a))
        self.assertEqual(ex.withdraw(ex.withdraw(both, [DIGEST_A]), [DIGEST_A]), b)
        self.assertEqual(ex.withdraw(both, [DIGEST_C]), both)
        self.assertEqual(ex.withdraw(both, [DIGEST_A, DIGEST_B])["scopes"], [])
        new = layers(b, baseline=a)
        self.assertEqual(new["new"], [[3, 0], [4, 0]])
        self.assertEqual(layers(both, baseline=a)["new"], [[3, 0], [4, 0]])

    def test_partial_status_and_grid_compatibility(self):
        part = ex.build_summary([contribution(self.B, DIGEST_B, "partial")])
        self.assertEqual(part["contributions"], [dict(digest=DIGEST_B, status="partial")])
        other_grid = ex.build_summary([contribution(self.A)], grid=ex.Grid(128))
        with self.assertRaisesRegex(ValueError, "Incompatible coverage grids"):
            ex.merge([summary(self.A), other_grid])
        with self.assertRaises(ValueError):
            ex.scope_layers(summary(self.A), baseline=other_grid)


class PathingTests(unittest.TestCase):
    def test_trapezoids_rasterize_per_plane_without_merging(self):
        planes = [dict(zplane=0, trapezoids=[square(0, 0, 256, 256)]),
                  dict(zplane=3, trapezoids=[dict(XTL=-600, XTR=-100, YT=-10, XBL=-700, XBR=-400, YB=-500)])]
        masks = ex.reachable_cells(planes)
        self.assertEqual(masks[0], frozenset({(0, 0)}))
        # Any positive-area overlap counts, so the sliver near (-256, -256) keeps (-1, -2).
        self.assertEqual(masks[3], frozenset((i, j) for i in (-3, -2, -1) for j in (-2, -1)))
        objects = [Plane(p["zplane"], [Trapezoid(*(t[k] for k in ("XTL", "XTR", "YT", "XBL", "XBR", "YB")))
                                       for t in p["trapezoids"]]) for p in planes]
        self.assertEqual(ex.reachable_cells(objects), masks)
        flipped = dict(XTL=-700, XTR=-400, YT=-500, XBL=-600, XBR=-100, YB=-10)
        self.assertEqual(ex.reachable_cells([dict(zplane=3, trapezoids=[flipped])])[3], masks[3])
        self.assertEqual(ex.reachable_cells([dict(zplane=1, trapezoids=[square(0, 5, 256, 5)])])[1], frozenset())
        for bad in ([dict(zplane=0, trapezoids=[]), dict(zplane=0, trapezoids=[])],
                    [dict(zplane=-1, trapezoids=[])], [dict(zplane=0, trapezoids=[dict(XTL=0)])],
                    [dict(zplane=0, trapezoids=[square(0, 0, math.inf, 1)])]):
            with self.assertRaisesRegex(ValueError, "^Invalid pathing$"):
                ex.reachable_cells(bad)
        with self.assertRaises(ValueError):
            ex.reachable_cells([dict(zplane=0, trapezoids=[square(0, 0, 10**7, 10**7)])])

    def test_percent_only_against_a_reachable_mask_of_the_same_scope(self):
        rows = [span(1), frame(1, 0, me(10, 10)), frame(1, 500, me(300, 10)),
                frame(1, 1000, me(10, 10, plane=2), other("enemy", 900, 600, plane=0))]
        result = summary(rows)
        self.assertNotIn("percent", json.dumps(result))
        for view in ex.scope_layers(result):
            self.assertEqual(view["coverage"]["status"], "unknown")
            self.assertIsNone(view["coverage"]["percent"])
        maps = [dict(map_id=7, plane_map=[[0, 5], [2, 9]],
                     planes=[dict(zplane=5, trapezoids=[square(0, 0, 1024, 1024)]),
                             dict(zplane=9, trapezoids=[])])]
        pathing = ex.pathing_masks(maps)
        view = layers(result, pathing=pathing)
        self.assertEqual(view["coverage"], dict(status="measured", reason=None, zplane=5, reachable=16,
                                                traversed=2, potential=0, outside=0, percent=12.5))
        self.assertEqual(len(view["reachable"]), 16)
        self.assertEqual(layers(result, plane=2, pathing=pathing)["coverage"]["reason"], "empty_mask")
        unmapped = ex.pathing_masks([dict(map_id=7, plane_map=[], planes=maps[0]["planes"])])
        self.assertEqual(layers(result, pathing=unmapped)["coverage"]["reason"], "plane_unmapped")
        self.assertIsNone(layers(result, pathing=unmapped)["reachable"])
        far = ex.pathing_masks([dict(map_id=7, plane_map=[[0, 5]],
                                     planes=[dict(zplane=5, trapezoids=[square(5000, 5000, 6000, 6000)])])])
        self.assertEqual(layers(result, pathing=far)["coverage"]["reason"], "plane_mismatch")
        self.assertEqual(layers(result, pathing={8: pathing[7]})["coverage"]["reason"], "no_reachable_mask")
        with self.assertRaises(ValueError):
            ex.pathing_masks([dict(map_id=7, plane_map=[[0, 5], [0, 6]], planes=[])])


class SummaryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def session(self, name="one", **kwargs):
        path = Path(world_demo.record(self.home / name, **kwargs))
        record, rows = load_session(path, allow_partial=True)
        return path, record, rows

    def test_synthetic_session_summary_is_canonical_and_free_of_identifying_fields(self):
        path, record, rows = self.session(gaps=(2500,), failures=(4500,))
        data = path.read_bytes()
        item, paths = ex.contribution(data, record, rows)
        self.assertEqual(item["digest"], path.stem)
        result = ex.build_summary([item])
        raw = ex.summary_bytes(result)
        self.assertEqual(raw, ex.summary_bytes(ex.build_summary([ex.contribution(data, record, rows)[0]])))
        self.assertEqual(ex.load_summary(raw), result)
        self.assertEqual(json.dumps(json.loads(raw), sort_keys=True, separators=(",", ":")).encode(), raw)
        self.assertEqual(set(keys(result)) & FORBIDDEN, set())
        text = raw.decode()
        self.assertNotIn(record["session"], text)
        self.assertNotIn("Synthetic", text)
        self.assertEqual([(s["map_id"], s["plane"]) for s in result["scopes"]], [(7, 0), (8, 0)])
        # The loading screen between maps never joins the two paths; the source error flags both sides.
        self.assertEqual(paths[(8, 0)], [[[0.0, 80.0]], [[0.0, 280.0]]])
        self.assertEqual(cells(result, "gap", 8), {(0, 0), (0, 1)})
        self.assertEqual(cells(result, "traversed", 7), {(-4, 0), (-3, 0), (-2, 0)})
        self.assertEqual(scope(result, 7)["potential"], {"declared": [0]})

    def test_load_summary_rejects_tampering_without_echo(self):
        base = json.loads(ex.summary_bytes(summary(MergeTests.A)))

        def broken(edit):
            value = json.loads(json.dumps(base))
            edit(value)
            return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()

        cases = [
            b"{}", b"\xff", ex.summary_bytes(base) + b" ", ex.summary_bytes(base).replace(b":", b": ", 1),
            broken(lambda v: v["scopes"][0]["counts"].update(cells=999)),
            broken(lambda v: v["scopes"][0]["cells"][0].update(traversed=[True])),
            broken(lambda v: v["scopes"][0]["cells"][0].update(t_ms=1)),
            broken(lambda v: v["scopes"][0]["cells"][0].update(observed={"self": [0]})),
            broken(lambda v: v["scopes"][0]["cells"][0].update(traversed=[3])),
            broken(lambda v: v["scopes"][0]["cells"][0].update(dwell_ms=[[0, 1.5]])),
            broken(lambda v: v["scopes"][0]["cells"].reverse()),
            broken(lambda v: v["rules"].update(max_speed=5000.0)),
            broken(lambda v: v["contributions"].append(dict(digest="SYNTHETIC_PROBE", status="complete"))),
            broken(lambda v: v.update(version=2)),
            b'{"format":"gwwb-coverage","format":"gwwb-coverage"}',
        ]
        for data in cases:
            with self.assertRaises(ValueError) as caught:
                ex.load_summary(data)
            self.assertEqual(str(caught.exception), "Invalid coverage summary")

    def test_cli_merges_offline_and_reports_constant_errors(self):
        first, _, _ = self.session("one")
        second, _, _ = self.session("two", until=3000)
        out = self.home / "out"

        def run(*args):
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = coverage_map.main([str(a) for a in args])
            return code, stdout.getvalue(), stderr.getvalue()

        code, _, _ = run(first, second, first, "--summary", out / "s.json", "--html", out / "c.html")
        self.assertEqual(code, 0)
        merged = ex.load_summary((out / "s.json").read_bytes())
        self.assertEqual({c["digest"] for c in merged["contributions"]}, {first.stem, second.stem})
        html = (out / "c.html").read_text(encoding="utf-8")
        self.assertIn("Private by default", html)
        self.assertNotRegex(html, r"<script[^>]+src|<link[^>]+href|https?://")
        report = json.loads(html.split('id="data">', 1)[1].split("</script>", 1)[0])
        self.assertEqual(report["state"], "ok")
        self.assertEqual({s["coverage"]["status"] for s in report["scopes"]}, {"unknown"})
        self.assertTrue(all(s["paths"] for s in report["scopes"]))

        # The same inputs against their own summary as baseline add nothing new.
        code, _, _ = run(first, second, "--baseline", out / "s.json", "--summary", out / "again.json",
                         "--html", out / "again.html")
        self.assertEqual(code, 0)
        self.assertEqual((out / "again.json").read_bytes(), (out / "s.json").read_bytes())
        again = (out / "again.html").read_text(encoding="utf-8")
        report = json.loads(again.split('id="data">', 1)[1].split("</script>", 1)[0])
        self.assertEqual(sum(s["counts"]["new"] for s in report["scopes"]), 0)

        # A summary input merges with a session; withdrawing restores the other contribution.
        code, _, _ = run(out / "s.json", "--withdraw", second.stem, "--summary", out / "w.json",
                         "--html", out / "w.html")
        self.assertEqual(code, 0)
        alone = ex.build_summary([ex.contribution(first.read_bytes(), *load_session(first))[0]])
        self.assertEqual((out / "w.json").read_bytes(), ex.summary_bytes(alone))
        report = json.loads((out / "w.html").read_text(encoding="utf-8").split('id="data">', 1)[1]
                            .split("</script>", 1)[0])
        self.assertTrue(all(s["paths"] == [] for s in report["scopes"]))

        probe = self.home / "probe.json"
        probe.write_text('{"format":"gwwb-session","note":"SYNTHETIC_ECHO_PROBE"}', encoding="utf-8")
        for args, message in (([probe], "input"), ([first, "--baseline", probe], "baseline"),
                              ([first, "--pathing", probe], "pathing"), ([self.home / "missing.json"], "input")):
            code, stdout, stderr = run(*args, "--summary", out / "bad.json", "--html", out / "bad.html")
            self.assertEqual(code, 2)
            self.assertEqual(stderr.strip(), coverage_map.ERRORS[message])
            self.assertFalse((out / "bad.json").exists())
            page = (out / "bad.html").read_text(encoding="utf-8")
            self.assertNotIn("SYNTHETIC_ECHO_PROBE", page + stdout + stderr)
            self.assertIn('"state":"error"', page)

        code, _, _ = run("--summary", out / "empty.json", "--html", out / "empty.html")
        self.assertEqual(code, 0)
        self.assertIn('"state":"empty"', (out / "empty.html").read_text(encoding="utf-8"))
        self.assertEqual(ex.load_summary((out / "empty.json").read_bytes())["contributions"], [])

        # Identical inputs give identical bytes, HTML included.
        run(first, second, "--summary", out / "s2.json", "--html", out / "c2.html")
        self.assertEqual((out / "c2.html").read_bytes(), (out / "c.html").read_bytes())

    def test_partial_sessions_need_explicit_consent(self):
        clock = Clock()
        recorder = WorldRecorder(SyntheticWorld(clock.elapsed), self.home / "crash", clock=clock.seconds)
        recorder.start()
        for t in (500, 1000, 1500):
            clock.ms = t
            recorder.tick()
        # Simulated crash, as in the world session tests: never sealed, then recovered.
        recorder.writer.barrier()
        recorder.journal.close()
        recorder.pool.shutdown(wait=True)
        recorder._guard.close()
        root = self.home / "crash" / "sessions" / "synthetic"
        recover(root, "synthetic")
        manifest, = root.glob("partial/*.json")
        out = self.home / "out"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            refused = coverage_map.main([str(manifest), "--summary", str(out / "s.json"),
                                         "--html", str(out / "c.html")])
            accepted = coverage_map.main([str(manifest), "--allow-partial", "--summary", str(out / "s.json"),
                                          "--html", str(out / "c.html")])
        self.assertEqual((refused, accepted), (2, 0))
        result = ex.load_summary((out / "s.json").read_bytes())
        self.assertEqual(result["contributions"], [dict(digest=manifest.stem, status="partial")])
        self.assertEqual(cells(result, "traversed"), {(-4, 0), (-3, 0)})

if __name__ == "__main__":
    unittest.main()
