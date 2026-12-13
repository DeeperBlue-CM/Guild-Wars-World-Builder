"""SYN-DELTA-E-01. The compressed visit is the only input to replay."""
import copy
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
import campaign
from replay_delta import snapshot
import rich_demo
import visit_backup
from WorldBuilder.gwwb_world.agent_events import PRODUCED
from WorldBuilder.gwwb_world.board import Board
from WorldBuilder.gwwb_world.controller import Controller
from WorldBuilder.gwwb_world.delta import Delta
from WorldBuilder.gwwb_world.profiles import replay_frames
from WorldBuilder.gwwb_world.recovery import Journal, recover
from WorldBuilder.gwwb_world.rich_source import RichSynthetic
from WorldBuilder.gwwb_world.segments import canonical, inspect_visit, manifest
from WorldBuilder.gwwb_world.visit import store_object


JOB = (16, "enemy", 1, 1)
SOURCE = "synthetic"


def frames(count):
    source = RichSynthetic()
    return [source.capture("enemy", n * 500) for n in range(count)]


def read(path, partial=False):
    return inspect_visit(path.read_bytes(), path.parent, JOB, SOURCE,
                         collect=True, allow_partial=partial)


class DeltaTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.board = self.root / "plan"
        self.board.mkdir()
        rich_demo.plan(self.board, [JOB])

    def test_only_changes_unknown_and_check_without_revision(self):
        frame = frames(1)[0]
        frame["window"].update(events=[], possibly_full=True)
        frame.update(quests=[], interactions=[])
        writer, reader = Delta(), Delta()
        def step(t):
            frame["t_ms"] = t
            delta = writer.encode(frame)
            self.assertEqual(canonical(reader.decode(json.loads(canonical(delta)))), canonical(frame))
            return delta
        initial = step(0)
        self.assertEqual(initial["risks"], {"possibly_full": True})
        for item in frame["entities"]:
            item["change"] = None
        self.assertEqual(step(500), {"t_ms": 500})
        item = frame["entities"][0]
        item["checked_ms"] = 1000
        self.assertEqual(step(1000)["changes"], [dict(local_id=1, check=True)])
        item["state"].update(bleeding=None)
        self.assertEqual(step(1500)["changes"], [dict(local_id=1, state={"bleeding": None})])
        item["state"].update(bleeding=False, z=-0.0)
        frame["window"]["possibly_full"] = False
        delta = step(2000)
        self.assertEqual(delta["risks"], {"possibly_full": False})
        self.assertEqual(delta["changes"], [dict(local_id=1, state={"bleeding": False, "z": -0.0})])
        item["state"]["z"] = 0.0
        self.assertIn("z", step(2500)["changes"][0]["state"])

    def test_seek_includes_events_before_next_sample_and_verifies_tail(self):
        source = frames(35)
        with patch("WorldBuilder.gwwb_world.controller.SAMPLE_BUDGET", 2700):
            path = rich_demo.record(self.board, JOB, RichSynthetic(), len(source))
        for t in (17000, 10500, 6999, 1500, 100, 0):
            point = snapshot(path, t, 100)
            expected = replay_frames(source, t)
            self.assertEqual(point["entities"], expected["entities"])
            self.assertEqual(point["observed_ms"], expected["observed_ms"])
            events = [e for f in source for e in f["window"]["events"] if t-100 <= e["t_ms"] <= t]
            self.assertEqual(point["events"], events)
        self.assertRaises(ValueError, snapshot, path, 18000)
        tail = json.loads(path.read_bytes())["segments"][-1]
        (path.parent / (tail + ".gws")).write_bytes(b"{}")
        self.assertRaises(ValueError, snapshot, path, 0)

    def test_all_events_full_replay_across_rotation_restore_and_campaign(self):
        reference = frames(42)
        with patch("WorldBuilder.gwwb_world.controller.SAMPLE_BUDGET", 2700):
            path = rich_demo.record(self.board, JOB, RichSynthetic(), len(reference))
        data = read(path)
        self.assertGreater(len(data["segments"]), 2)
        self.assertEqual(canonical(data["rich"]), canonical(reference))
        events = [e for frame in data["rich"] for e in frame["window"]["events"]]
        self.assertEqual({e["code"] for e in events}, PRODUCED)
        self.assertTrue(any(a == b for a, b in zip(events, events[1:])))
        for t in (0, 1000, 6000, 8500, 10200, 20500):
            self.assertEqual(replay_frames(data["rich"], t), replay_frames(reference, t))
        parts = [json.loads((path.parent / (key + ".gws")).read_bytes()) for key in data["segments"]]
        rows = [row for part in parts for row in part["samples"]]
        self.assertEqual(len(rows), len(reference))
        self.assertTrue(all("observations" not in row and "entities" not in row for row in rows))
        self.assertTrue(any("left" in row for row in rows))
        catalog = campaign.campaign(self.board)
        snapshot = self.root / "copy"
        digest = visit_backup.create(self.board, snapshot)
        self.assertEqual(visit_backup.verify(snapshot, digest), 1)
        restored = self.root / "restored"
        self.assertEqual(visit_backup.restore(snapshot, restored, digest), 1)
        self.assertEqual(read(restored / SOURCE / path.name), data)
        self.assertEqual(campaign.campaign(restored), catalog)
        broken = path.parent / (data["segments"][1] + ".gws")
        broken.write_bytes(b"{}")
        self.assertRaises(ValueError, read, path)
        self.assertEqual(Board(self.board, "a" * 32, SOURCE).snapshot()[0][JOB], "damaged")

    def test_resealed_invalid_deltas_are_rejected(self):
        path = rich_demo.record(self.board, JOB, RichSynthetic(), 7)
        header = json.loads(path.read_bytes())
        part = json.loads((path.parent / (header["segments"][0] + ".gws")).read_bytes())
        for edit in (
            lambda r: r[0]["changes"][0]["profile"].update(name="private"),
            lambda r: r[0]["changes"][0]["state"].update(hp=True),
            lambda r: r[1].update(t_ms=0),
            lambda r: r[1].update(extra="private"),
            lambda r: r[1].update(left=[999]),
            lambda r: r[1].update(changes=[dict(local_id=1)]),
            lambda r: r[1].update(changes=[dict(local_id=1, state={"x": 12.25})]),
            lambda r: r[1].update(changes=[dict(local_id=1, profile={})]),
            lambda r: r[1].update(risks={"possibly_full": False}),
            lambda r: r[1].update(interactions=[dict(t_ms=500, interaction=999, response=42, for_choice=1)]),
            lambda r: r[1].update(quests=[dict(t_ms=500, quest=501, state="active")]),
            lambda r: r[1].update(events=[dict(t_ms=500, code=1, actor=999, recipient=None,
                                             kind="skill", value=1, unit=None, magnitude=None)]),
        ):
            mutated = copy.deepcopy(part)
            edit(mutated["samples"])
            digest = store_object(path.parent, canonical(mutated), ".gws").stem
            raw = manifest(JOB, SOURCE, header["session"], header["duration_ms"], [digest], "complete", 4)
            with self.assertRaises(ValueError):
                inspect_visit(raw, path.parent)
        with self.assertRaises(ValueError):
            manifest((16, "gadget", 1, 1), "py4gw-reforged", header["session"], 0, [digest], "complete", 4)

    def test_recover_after_rotation_and_torn_tail(self):
        reference = frames(18)
        j = Journal(self.root, JOB, SOURCE, rich=True)
        for frame in reference:
            j.append_frame(frame, 2600)
        j.close()
        self.assertTrue(j.segments)
        with j.path.open("ab") as stream:
            stream.write(b'[broken')
        self.assertEqual(recover(self.root, SOURCE), (1, 1))
        recovered, = (self.root / "partial").glob("*.json")
        self.assertEqual(read(recovered, True)["rich"], reference)
        self.assertRaises(ValueError, read, recovered)
        self.assertEqual(recover(self.root, SOURCE), (0, 0))

    def test_exact_rotation_margin_preserves_both_frames(self):
        source = frames(2)
        encoder = Delta()
        budget = sum(len(canonical(encoder.encode(f))) + 1 for f in source) - 1
        with patch("WorldBuilder.gwwb_world.recovery.MAX_BYTES", budget + 512):
            j = Journal(self.root, JOB, SOURCE, rich=True)
            for frame in source:
                j.append_frame(frame, budget)
            j.close()
            self.assertEqual(len(j.segments), 1)
            self.assertEqual(recover(self.root, SOURCE), (1, 0))
        p, = (self.root / "partial").glob("*.json")
        self.assertEqual(read(p, True)["rich"], source)

    def test_sync_failure_does_not_promote_or_advance(self):
        clock = [0]
        c = Controller(RichSynthetic(), self.root / "local", self.board, "d" * 32,
                       clock=lambda: clock[0])
        self.addCleanup(c.close)
        c.request[1].result(15)
        c.tick()
        c.command("claim", JOB)
        c.request[1].result(15)
        c.tick()
        c.command("start", JOB)
        c.tick()
        clock[0] = 0.5
        with patch("WorldBuilder.gwwb_world.recovery.os.fsync", side_effect=OSError("disk")):
            with self.assertRaises(ValueError):
                c.tick()
        self.assertTrue(c.partial)
        self.assertIsNone(c.active)
        self.assertEqual(c.journal.encoder.last, 0)
        c.command("retry")
        self.assertIsNone(c.pending)
        partial, = (c.directory / "partial").glob("*.json")
        self.assertEqual(read(partial, True)["rich"], frames(1))
        self.assertFalse(list((self.board / SOURCE).glob("*.json")))

    def test_restart_after_offline_with_one_segment(self):
        local = self.root / "private"
        def open_visit():
            c = Controller(RichSynthetic(), local, self.board, "e" * 32, clock=lambda: 0)
            self.addCleanup(c.close)
            c.request[1].result(15)
            c.tick()
            return c
        c = open_visit()
        c.command("claim", JOB)
        c.request[1].result(15)
        c.tick()
        c.command("start", JOB)
        c.tick()
        with patch.object(Board, "submit", side_effect=OSError("offline")):
            c.command("stop")
            c.request[1].exception(15)
            c.tick()
        self.assertEqual(c.pending, JOB)
        c.close()
        c = open_visit()
        self.assertEqual(c.pending, JOB)
        c.command("retry")
        c.request[1].result(15)
        c.tick()
        self.assertEqual(c.jobs[JOB], "submitted")
        path, = (local / "archive").glob("*.json")
        self.assertEqual(read(path)["rich"], frames(1))
        self.assertFalse(list((local / "pending").glob("*.gws")))

    def test_failure_does_not_journal_free_text(self):
        j = Journal(self.root, JOB, SOURCE, rich=True)
        good, bad = frames(2)
        with self.assertRaises(ValueError):
            j.append_frame(good, 1)
        self.assertEqual(j.encoder.last, -1)
        j.append_frame(good, 5000)
        bad["entities"][0]["state"]["user"] = "PRIVATE_CREDENTIAL"
        with self.assertRaises(ValueError):
            j.append_frame(bad, 5000)
        j.close()
        self.assertNotIn(b"PRIVATE_CREDENTIAL", j.path.read_bytes())
        self.assertEqual(recover(self.root, SOURCE), (1, 0))
        path, = (self.root / "partial").glob("*.json")
        self.assertEqual(sha256(path.read_bytes()).hexdigest(), path.stem)
        self.assertEqual(read(path, True)["rich"], [good])
