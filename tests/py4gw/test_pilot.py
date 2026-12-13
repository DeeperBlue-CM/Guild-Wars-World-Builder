"""SYN-A5-01. Two local widget homes and a temporary, directly shared directory."""

from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

FOLDER = Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"
sys.path.insert(0, str(FOLDER))
from gwwb_world import create
from gwwb_world.atlas import build_board
from gwwb_world.visit import validate_visit
from gwwb_world.provider import Synthetic


FIRST = (12, "npc", 1, 1)
SECOND = (12, "npc", 2, 1)
PRIVATE_LABEL = "SYN-A5-LOCAL-ONLY"


def settle(app):
    """Wait for the filesystem worker, then consume its result through the widget."""
    if app.controller.request:
        app.controller.request[1].exception(timeout=10)
    app.update()


def command(app, action, job=None):
    app.controller.command(action, job)
    settle(app)


class PilotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.share = self.root / "shared"
        self.share.mkdir()
        fields = ("map_id", "category", "context", "slot")
        plan = dict(version=1, jobs=[dict(zip(fields, job)) for job in (FIRST, SECOND)])
        self.plan = json.dumps(plan).encode()
        (self.share / "plan.json").write_bytes(self.plan)
        for home in ("A", "B"):
            directory = self.root / home
            directory.mkdir()
            settings = dict(source="synthetic", team_folder=str(self.share),
                            dialogue_catalog=[dict(id=11, text=PRIVATE_LABEL, choices=[])])
            (directory / "settings.json").write_text(json.dumps(settings), encoding="utf-8")

    def start(self, name):
        app = create(self.root / name)
        # Preserve the A5 v2 scenario that injects sample/context observations.
        app.controller.provider = Synthetic()
        self.addCleanup(app.controller.close)
        app.controller.clock = lambda: 10.0
        settle(app)
        self.assertTrue(app.snapshot["shared"])
        self.assertEqual(app.snapshot["source"], "synthetic")
        return app

    def test_two_contributors_offline_restart_and_final_atlas(self):
        a, b = self.start("A"), self.start("B")
        command(a, "claim", FIRST)
        self.assertEqual(a.snapshot["jobs"][FIRST], "mine")
        # B still has the old snapshot. Its claim must fail at the shared board.
        self.assertEqual(b.snapshot["jobs"][FIRST], "open")
        command(b, "claim", FIRST)
        self.assertTrue(b.snapshot["error"])
        command(b, "refresh")
        self.assertEqual(b.snapshot["jobs"][FIRST], "busy")
        command(b, "claim", SECOND)
        self.assertEqual(b.snapshot["jobs"][SECOND], "mine")

        # Interrupt one local attempt. Its partial archive must never enter the plan.
        command(b, "start", SECOND)
        b.controller.clock = lambda: 12.0
        b.update()
        self.assertIsNone(b.snapshot["active"])
        self.assertTrue(b.snapshot["error"])
        partial, = (b.controller.directory / "partial").glob("*.json")
        private_bytes = partial.read_bytes()
        self.assertFalse(list((self.share / "synthetic").glob("*.json")))

        # The same sector has a shared model and one additional observation
        # under the active quest. Only the synthetic provider is varied.
        provider = a.controller.provider
        common = provider.sample("npc")[0]
        extra = dict(common, local_id=2, model_id=17, x=common["x"]+10)
        with patch.object(provider, "sample", return_value=[common, extra]), \
                patch.object(provider, "context", return_value=([dict(id=81, state="active")], None)), \
                patch.object(b.controller.provider, "context",
                             return_value=([dict(id=81, state="completed")], None)):
            command(a, "start", FIRST)
            command(b, "start", SECOND)
            self.assertEqual((a.snapshot["active"], b.snapshot["active"]), (FIRST, SECOND))
            offline = self.share.rename(self.root / "offline")
            a.controller.clock = lambda: 10.5
            b.controller.clock = lambda: 12.5
            a.update()
            b.update()
            a.controller.clock = lambda: 11.0
            a.update()
            self.assertEqual((a.snapshot["samples"], b.snapshot["samples"]), (3, 2))
            command(a, "stop")
            self.assertTrue(a.snapshot["error"])
            self.assertEqual(a.snapshot["pending"], FIRST)
            pending, = (a.controller.directory / "pending").glob("*.json")
            original = pending.read_bytes()
            a.controller.close()
            restored = self.start("A")
            self.assertEqual(restored.snapshot["pending"], FIRST)
            self.assertEqual(pending.read_bytes(), original)
            self.assertFalse(self.share.exists())
            self.assertFalse(list((offline / "synthetic").glob("*.json")))
            offline.rename(self.share)
            command(b, "stop")

        self.assertEqual(b.snapshot["jobs"][SECOND], "submitted")
        incomplete = build_board(self.share, "synthetic", self.root / "incomplete.html")
        self.assertEqual(incomplete["missing"], [FIRST])
        self.assertEqual(incomplete["quality"]["totals"]["samples"], 2)
        command(restored, "retry")
        self.assertIsNone(restored.snapshot["pending"])
        self.assertFalse(pending.exists())
        for app in (restored, b):
            command(app, "refresh")
            self.assertEqual(app.snapshot["jobs"], {FIRST: "submitted", SECOND: "submitted"})

        digests = []
        expected = {"plan.json", "synthetic"}
        for job, app, count in [(FIRST, restored, 3), (SECOND, b, 2)]:
            stem = "synthetic/" + "-".join(map(str, job))
            expected.update(stem + suffix for suffix in (".claim", ".lock", ".json"))
            submitted = (self.share / (stem + ".json")).read_bytes()
            archive, = (app.controller.directory / "archive").glob("*.json")
            self.assertEqual(archive.read_bytes(), submitted)
            self.assertEqual(archive.stem, sha256(submitted).hexdigest())
            digests.append(archive.stem)
            if job == FIRST:
                self.assertEqual(submitted, original)
            visit = validate_visit(submitted, job, "synthetic")
            self.assertEqual([s["t_ms"] for s in visit["samples"]], [i*500 for i in range(count)])

        command(restored, "atlas")
        self.assertFalse(restored.snapshot["error"])
        atlas = restored.controller.directory / "Atlas.html"
        rebuilt = self.root / "replay.html"
        payload = build_board(self.share, "synthetic", rebuilt)
        self.assertEqual(atlas.read_bytes(), rebuilt.read_bytes())
        self.assertEqual(payload["planned"], 2)
        self.assertEqual(payload["missing"], [])
        self.assertEqual(payload["digests"], digests)
        quality = payload["quality"]
        rows = quality["visits"]
        self.assertEqual([(r["context"], r["samples"]) for r in rows], [(1, 3), (2, 2)])
        self.assertEqual([r["sha256"] for r in rows], digests)
        self.assertEqual(quality["totals"]["samples"], 5)
        self.assertEqual(quality["totals"]["observations"], 8)
        self.assertIsNone(quality["source_losses"])
        self.assertTrue(all(r["source_losses"] is None for r in rows))
        condition, = payload["analysis"]["conditions"]
        self.assertEqual((condition["quest_id"], condition["model_id"]), (81, 17))

        self.assertEqual(partial.read_bytes(), private_bytes)
        self.assertEqual((self.share / "plan.json").read_bytes(), self.plan)
        entries = list(self.share.rglob("*"))
        self.assertEqual({p.relative_to(self.share).as_posix() for p in entries}, expected)
        private = [private_bytes, PRIVATE_LABEL.encode(),
                   *((self.root / home / "owner.key").read_bytes() for home in ("A", "B"))]
        for path in entries:
            if path.is_file():
                data = path.read_bytes()
                self.assertFalse(any(value in data for value in private), path.name)
