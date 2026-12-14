"""SYN-WORLD-02. The independent Rust reader and the Python reference agree on world sessions.

Sessions come from the SYN-WORLD-01 synthetic recorder (tools/py4gw/world_demo.py),
then are re-sealed after deliberate damage so that semantic rules are checked
independently from the digests. Everything is generated in temporary folders.
"""
import copy
import hashlib
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
import world_demo  # noqa: E402
from WorldBuilder.gwwb_world.world_delta import SessionCodec  # noqa: E402
from WorldBuilder.gwwb_world.world_store import canonical, load_session  # noqa: E402

ERRORS = ("gwwb-kit: Invalid world session", "gwwb-kit: Cannot open world session")
KIT = None


def setUpModule():
    global KIT
    if shutil.which("cargo") is None:
        raise unittest.SkipTest("cargo is not installed")
    build = subprocess.run(["cargo", "build", "--quiet", "--locked", "--offline"], cwd=ROOT,
                           capture_output=True, text=True, check=False)
    if build.returncode != 0:
        raise AssertionError(build.stderr)
    meta = subprocess.run(["cargo", "metadata", "--format-version", "1", "--no-deps", "--offline", "--locked"],
                          cwd=ROOT, capture_output=True, text=True, check=True)
    target = Path(json.loads(meta.stdout)["target_directory"]) / "debug"
    KIT = next(p for p in (target / "gwwb-kit.exe", target / "gwwb-kit") if p.is_file())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def seal(record):
    """Canonical manifest bytes for any record, including deliberately invalid ones."""
    record = {k: v for k, v in record.items() if k != "seal"}
    return canonical(dict(record, seal=sha(canonical(record))))


def publish(folder, record, parts):
    """Write segments and a manifest named by their digests. Returns the manifest path."""
    folder.mkdir(parents=True, exist_ok=True)
    segments = []
    for index, rows in enumerate(parts):
        raw = canonical(dict(format="gwwb-session", index=index, rows=rows, session=record["session"],
                             source=record["source"], version=1))
        (folder / (sha(raw) + ".gws")).write_bytes(raw)
        segments.append(sha(raw))
    data = seal(dict(record, segments=segments))
    path = folder / (sha(data) + ".json")
    path.write_bytes(data)
    return path


def summary(rows):
    codec = SessionCodec()
    for row in rows:
        codec.decode(copy.deepcopy(row))
    return codec.summary(), codec.last_t


def python_verdict(path, allow_partial):
    try:
        record, _ = load_session(path, allow_partial=allow_partial)
    except ValueError:
        return None
    return record


def rust_verdict(case, path, allow_partial):
    args = [str(KIT), "session", *(["--allow-partial"] if allow_partial else []), str(path)]
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        case.assertEqual(result.stdout, "")
        case.assertIn(result.stderr.strip(), ERRORS)
        return None
    case.assertEqual(result.stderr, "")
    return json.loads(result.stdout)


class Session:
    """One recorded session: manifest record, raw rows and decoded rows."""

    def __init__(self, path):
        self.path = Path(path)
        data = self.path.read_bytes()
        self.record = json.loads(data)
        self.rows = []
        for digest in self.record["segments"]:
            self.rows += json.loads((self.path.parent / (digest + ".gws")).read_bytes())["rows"]
        _, self.decoded = load_session(self.path, allow_partial=True)

    def variant(self, folder, rows=None, parts=None, **changes):
        rows = copy.deepcopy(self.rows if rows is None else rows)
        record = dict(self.record, **changes)
        return publish(folder, record, parts if parts is not None else [rows])


class CrossReaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.home = Path(temp.name)
        cls.sessions = {
            "default": Session(world_demo.record(cls.home / "default")),
            "gap": Session(world_demo.record(cls.home / "gap", gaps={1000, 1500, 2000})),
            "failure": Session(world_demo.record(cls.home / "failure", failures={1500})),
        }
        cls.sessions["enriched"] = Session(enriched(cls.sessions["default"], cls.home / "enriched"))
        cls.count = 0

    def folder(self):
        type(self).count += 1
        return self.home / "cases" / str(self.count)

    def agree(self, path, *, accepted=None, partial=False, modes=(False, True)):
        """Assert that both readers give the same verdict in each mode."""
        verdicts = []
        for allow_partial in modes:
            python = python_verdict(path, allow_partial)
            rust = rust_verdict(self, path, allow_partial)
            self.assertEqual(python is not None, rust is not None, (path, allow_partial))
            if python is not None:
                total = python["summary"]
                self.assertEqual((rust["status"], rust["frames"], rust["tracks"], rust["events"],
                                  rust["spans"], rust["duration_ms"], rust["segments"]),
                                 (python["status"], total["frames"], total["tracks"], total["events"],
                                  len(total["spans"]), python["duration_ms"], len(python["segments"])))
                self.assertEqual(rust["sha256"], path.stem)
                self.assertEqual(rust["open_span"], total["spans"][-1]["end"] is None)
                self.assertNotIn(python["session"], json.dumps(rust))
            verdicts.append(python is not None)
        if accepted is not None:
            self.assertEqual(verdicts, [accepted and not partial, accepted])
        return verdicts

    # Recorded sessions --------------------------------------------------------

    def test_recorded_sessions_are_accepted_by_both(self):
        for name, session in self.sessions.items():
            with self.subTest(name):
                self.agree(session.path, accepted=True)
        ends = {name: [s["end"] for s in session.record["summary"]["spans"]]
                for name, session in self.sessions.items()}
        self.assertIn("gap", ends["gap"])
        self.assertIn("source_error", ends["failure"])
        rows = self.sessions["enriched"].rows
        self.assertTrue(any("interactions" in r for r in rows) and any("quests" in r for r in rows))

    def test_kind_counts_match_decoded_tracks(self):
        session = self.sessions["default"]
        rust = rust_verdict(self, session.path, False)
        kinds = {}
        for row in session.rows:
            for track in row.get("new", []):
                kinds[track["kind"]] = kinds.get(track["kind"], 0) + 1
        self.assertEqual(rust["kinds"], kinds)

    def test_segment_boundaries_anywhere(self):
        session = self.sessions["gap"]
        rows = session.rows
        for cuts in ([1], [len(rows) // 2], [1, 2, len(rows) - 1]):
            parts = [rows[a:b] for a, b in zip([0, *cuts], [*cuts, len(rows)])]
            with self.subTest(cuts=cuts):
                self.agree(session.variant(self.folder(), parts=parts), accepted=True)
                self.agree(session.variant(self.folder(), parts=parts[::-1]), accepted=False)
        self.agree(session.variant(self.folder(), parts=[rows, []]), accepted=False)

    def test_partial_is_accepted_only_as_partial(self):
        session = self.sessions["default"]
        rows = session.rows[:-1]
        self.assertEqual(session.rows[-1]["row"], "break")
        total, last = summary(rows)
        self.assertIsNone(total["spans"][-1]["end"])
        partial = session.variant(self.folder(), rows, status="partial", summary=total, duration_ms=last)
        self.agree(partial, accepted=True, partial=True)
        complete = session.variant(self.folder(), rows, status="complete", summary=total, duration_ms=last)
        self.agree(complete, accepted=False)
        closed = session.variant(self.folder(), status="partial")
        self.agree(closed, accepted=True, partial=True)

    # Damaged copies -------------------------------------------------------------

    def test_tampered_copies_fail_in_both(self):
        session = self.sessions["default"]
        data = session.path.read_bytes()
        folder = self.folder()
        shutil.copytree(session.path.parent, folder)
        # Edited bytes under a matching name: the seal no longer matches.
        edited = data.replace(b'"frames":', b'"frames":1')
        (folder / (sha(edited) + ".json")).write_bytes(edited)
        self.agree(folder / (sha(edited) + ".json"), accepted=False)
        # Edited bytes under the original name.
        (folder / session.path.name).write_bytes(edited)
        self.agree(folder / session.path.name, accepted=False)
        # A damaged and a missing segment.
        folder = self.folder()
        shutil.copytree(session.path.parent, folder)
        segment = folder / (session.record["segments"][0] + ".gws")
        segment.write_bytes(segment.read_bytes().replace(b'"t_ms":500', b'"t_ms":501', 1))
        self.agree(folder / session.path.name, accepted=False)
        segment.unlink()
        self.agree(folder / session.path.name, accepted=False)

    def test_resealed_semantic_damage_fails_in_both(self):
        session = self.sessions["default"]
        total = session.record["summary"]
        cases = {
            "summary": dict(summary=dict(total, frames=total["frames"] + 1)),
            "duration": dict(duration_ms=session.record["duration_ms"] + 1),
            "status": dict(status="saved"),
            "producer": dict(producer="gwwb-world/2"),
        }
        for name, changes in cases.items():
            with self.subTest(name):
                self.agree(session.variant(self.folder(), **changes), accepted=False)
        for name, edit in row_damage(session).items():
            with self.subTest(name):
                rows = copy.deepcopy(session.rows)
                edit(rows)
                self.agree(session.variant(self.folder(), rows), accepted=False)

    def test_random_damage_agrees(self):
        rng = random.Random(20261214)
        for name in ("default", "enriched", "failure"):
            session = self.sessions[name]
            for _ in range(80):
                rows = copy.deepcopy(session.rows)
                where = mutate(rng, rows)
                if where is None:
                    continue
                with self.subTest(session=name, where=where):
                    self.agree(session.variant(self.folder(), rows), modes=(True,))

    def test_both_reject_non_integer_identifiers(self):
        """Python once accepted these because 1 == 1.0 == True. Both readers now compare JSON bytes."""
        session = self.sessions["default"]
        for name, edit in laxness_examples(session).items():
            with self.subTest(name):
                rows = copy.deepcopy(session.rows)
                edit(rows)
                path = session.variant(self.folder(), rows)
                self.assertIsNone(rust_verdict(self, path, True))
                self.assertIsNone(python_verdict(path, True))
        total = session.record["summary"]
        path = session.variant(self.folder(), summary=dict(total, events=float(total["events"])))
        self.assertIsNone(rust_verdict(self, path, True))
        self.assertIsNone(python_verdict(path, True))


def enriched(session, home):
    """Re-encode the default scenes with dialogue and quest rows using the Python encoder."""
    codec = SessionCodec()
    rows, frame_index = [], 0
    for row in session.decoded:
        kind = row.get("row")
        if kind == "span":
            rows.append(codec.open_span(row["t_ms"], row["map_id"], row["instance_ms"], row["interval_ms"],
                                        row["capabilities"]))
            continue
        if kind == "break":
            rows.append(codec.close_span(row["t_ms"], row["reason"]))
            continue
        scene = {k: copy.deepcopy(row[k]) for k in ("t_ms", "instance_ms", "tracks", "events",
                                                  "interactions", "quests", "risks")}
        t = scene["t_ms"]
        npc = [x["id"] for x in scene["tracks"] if x["kind"] == "npc_minipet"]
        if frame_index == 1 and npc:
            scene["interactions"] = [dict(t_ms=t, instance=1, subject=npc[0], interaction=1, gadget=False,
                                          context=5, dialogue=None, offered=[2, 3], inferred=[4])]
            scene["quests"] = [dict(t_ms=t, quest=4, state="active")]
        elif frame_index == 2:
            scene["interactions"] = [dict(t_ms=t, interaction=1, sent=3, offered_natively=True),
                                     dict(t_ms=t, interaction=1, response=9, for_choice=3)]
            scene["quests"] = [dict(t_ms=t, quest=4, state="completed")]
        elif frame_index == 3:
            scene["interactions"] = [dict(t_ms=t, instance=1, subject=99, interaction=2, gadget=True,
                                          context=None, dialogue=None, offered=[], inferred=[])]
        rows.append(codec.encode(scene))
        frame_index += 1
    record = dict(session.record, summary=codec.summary(), duration_ms=codec.last_t)
    return publish(home, record, [rows])


def frames(rows):
    return [r for r in rows if r["row"] == "frame"]


def row_damage(session):
    """Named semantic damage. Each edit keeps canonical bytes valid."""
    scenes = {r["t_ms"]: r for r in session.decoded if r.get("row") not in ("span", "break")}

    def first(rows, predicate):
        return next(r for r in frames(rows) if predicate(r))

    def non_minimal(rows):
        row = first(rows, lambda r: r.get("changes") and r["t_ms"] > 0)
        change = row["changes"][0]
        previous = max(t for t in scenes if t < row["t_ms"])
        old = next(x for x in scenes[previous]["tracks"] if x["id"] == change["id"])
        key = next(k for k in old["state"] if k not in change.get("state", {}))
        change.setdefault("state", {})[key] = old["state"][key]

    def empty_change(rows):
        row = first(rows, lambda r: r.get("changes"))
        row["changes"][0] = {"id": row["changes"][0]["id"]}

    def empty_state(rows):
        row = first(rows, lambda r: r.get("changes"))
        row["changes"][0]["state"] = {}

    def same_profile(rows):
        row = first(rows, lambda r: r.get("changes"))
        track = next(x for x in frames(rows)[0]["new"] if x["id"] == row["changes"][0]["id"])
        row["changes"][0]["profile"] = {"level": track["profile"]["level"]}

    def unknown_field(rows):
        frames(rows)[1]["chat"] = 1

    def unknown_state_field(rows):
        frames(rows)[0]["new"][0]["state"]["name"] = None

    def id_reuse(rows):
        second = [r for r in rows if r["row"] == "span"][1]
        row = rows[rows.index(second) + 1]
        row["new"][0]["id"] = 1

    def owner_hidden(rows):
        row = frames(rows)[0]
        living = next(x for x in row["new"] if x["kind"] == "enemy")
        living["state"]["owner"] = 10_000

    def owner_self(rows):
        row = frames(rows)[0]
        living = next(x for x in row["new"] if x["kind"] == "enemy")
        living["state"]["owner"] = living["id"]

    def event_early(rows):
        row = first(rows, lambda r: r.get("events") and r["t_ms"] > 0)
        previous = max(t for t in scenes if t < row["t_ms"])
        row["events"][0]["t_ms"] = previous

    def event_late(rows):
        row = first(rows, lambda r: r.get("events"))
        row["events"][-1]["t_ms"] = row["t_ms"] + 1

    def event_unordered(rows):
        row = first(rows, lambda r: len(r.get("events", [])) > 1 and r["events"][0]["t_ms"] < r["events"][-1]["t_ms"])
        row["events"].reverse()

    def two_selves(rows):
        row = frames(rows)[0]
        enemy = next(x for x in row["new"] if x["kind"] == "enemy")
        player = next(x for x in row["new"] if x["kind"] == "self")
        enemy.update(kind="self", profile=copy.deepcopy(player["profile"]), state=copy.deepcopy(player["state"]))

    def casting_skill(rows):
        frames(rows)[0]["new"][0]["state"]["casting_skill"] = 5

    def risk_unchanged(rows):
        frames(rows)[1]["risks"] = {"possibly_full": False}

    def instance_backwards(rows):
        frames(rows)[1]["instance_ms"] = 1

    def left_unknown(rows):
        frames(rows)[1]["left"] = [10_000]

    def span_skipped(rows):
        [r for r in rows if r["row"] == "span"][1]["span"] = 3

    def frame_after_break(rows):
        index = next(i for i, r in enumerate(rows) if r["row"] == "break")
        rows.insert(index + 1, dict(row="frame", t_ms=rows[index]["t_ms"] + 1, span=1))

    return {f.__name__: f for f in (non_minimal, empty_change, empty_state, same_profile, unknown_field,
                                    unknown_state_field, id_reuse, owner_hidden, owner_self, event_early,
                                    event_late, event_unordered, two_selves, casting_skill, risk_unchanged,
                                    instance_backwards, left_unknown, span_skipped, frame_after_break)}


def laxness_examples(session):
    def span_float(rows):
        rows[1]["span"] = 1.0

    def span_bool(rows):
        rows[0]["span"] = True

    def left_float(rows):
        row = next(r for r in frames(rows) if r.get("left"))
        row["left"][0] = float(row["left"][0])

    def change_id_float(rows):
        row = next(r for r in frames(rows) if r.get("changes"))
        row["changes"][0]["id"] = float(row["changes"][0]["id"])

    return {f.__name__: f for f in (span_float, span_bool, left_float, change_id_float)}


def mutate(rng, rows):
    """Damage one value somewhere in the rows. Returns (path, mutation) or None."""
    index = rng.randrange(len(rows))
    path, parent, key = [index], rows, index
    node = rows[index]
    while isinstance(node, (dict, list)) and node and rng.random() < 0.8:
        key = rng.choice(sorted(node)) if isinstance(node, dict) else rng.randrange(len(node))
        parent, node = node, node[key]
        path.append(key)
    choices = ["null", "true", "string", "list", "delete", "duplicate"]
    if type(node) is int:
        choices += ["plus", "minus", "float"] * 3
    if type(node) is float:
        choices += ["integer", "negate", "nudge"] * 2
    mutation = rng.choice(choices)
    value = {"null": None, "true": True, "string": "x", "list": []}.get(mutation)
    if mutation == "plus":
        value = node + 1
    elif mutation == "minus":
        value = node - 1
    elif mutation == "float":
        value = float(node)
    elif mutation == "integer":
        value = int(node) if abs(node) < 2**62 else None
    elif mutation == "negate":
        value = -node
    elif mutation == "nudge":
        value = node + 0.5
    if mutation == "delete":
        if isinstance(parent, dict):
            del parent[key]
        else:
            parent.pop(key)
    elif mutation == "duplicate":
        if not isinstance(parent, list):
            return None
        parent.insert(key, copy.deepcopy(node))
    else:
        if value == node and type(value) is type(node):
            return None
        parent[key] = value
    return tuple(path), mutation


if __name__ == "__main__":
    unittest.main()
