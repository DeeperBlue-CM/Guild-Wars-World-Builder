"""SYN-AUDIT-01. Read-only quality audit of world sessions, on invented rows."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
import session_audit  # noqa: E402

MODEL = 4711  # Invented. Must never be printed.


def track(tid, kind="npc_minipet", model=MODEL, x=100.0, plane=0, profile=None, **state):
    body = dict(x=x, y=-50.0, plane=plane, casting_skill=None, owner=None)
    body.update(state)
    return dict(id=tid, kind=kind, model=model, revision=1, checked_ms=0, profile=profile, state=body)


def frame(t_ms, *tracks, span=1, **extra):
    row = dict(t_ms=t_ms, span=span, tracks=list(tracks), events=[], interactions=[], quests=[],
               risks={}, left=[])
    row.update(extra)
    return row


def session():
    me = lambda: track(1, kind="self", model=900)  # noqa: E731
    rows = [dict(row="span", span=1, t_ms=0, map_id=8, interval_ms=500, capabilities=dict(events="peek"))]
    rows += [frame(500, me(), track(2)), frame(1000, me(), track(2)),
             frame(1500),  # An empty host read, as seen in the field before the fix.
             frame(2000, me(), track(3), track(4, x=4000.0)),  # 3 restarts 2 in place, 4 stands apart.
             frame(3000, me(), track(3), track(4, x=4000.0)),  # A late sample: 1000 ms after the last.
             dict(row="break", span=1, t_ms=3500, reason="stop")]
    return dict(session="s" * 64, duration_ms=3500), rows


class AuditTests(unittest.TestCase):
    def run_audit(self, *sessions, decor=()):
        with mock.patch.object(session_audit, "load_session", side_effect=list(sessions)), \
                mock.patch.object(session_audit.world_props, "list_snapshots", return_value=list(decor)), \
                mock.patch.object(session_audit.world_props, "load", side_effect=lambda snap: snap):
            return session_audit.audit([Path("a")] * len(sessions), decor_root=Path("root"))

    def test_counts_dropouts_fragments_and_lower_bound(self):
        report = self.run_audit(session())
        item = report["sessions"][0]
        self.assertEqual(item["empty_frames"], 1)
        self.assertEqual(item["frames_without_self"], 1)
        self.assertEqual(item["cadence"]["late"], 1)
        npc = item["kinds"]["npc_minipet"]
        self.assertEqual(npc["tracks"], 3)
        self.assertEqual(npc["likely_fragments"], 1)  # Inference: 3 restarts 2, 4 is too far.
        self.assertEqual(npc["at_least"], 2)
        self.assertEqual(item["kinds"]["self"]["tracks"], 1)

    def test_unknown_is_counted_never_zero(self):
        record, rows = session()
        rows[1]["tracks"][1]["profile"] = dict(primary=None, level=20)
        item = self.run_audit((record, rows))["sessions"][0]
        self.assertEqual(item["unknown_state"]["npc_minipet"]["casting_skill"], item["seen_state"]["npc_minipet"])
        self.assertEqual(item["seen_profile"]["npc_minipet"], 1)
        self.assertEqual(item["unknown_profile"]["npc_minipet"]["primary"], 1)
        self.assertEqual(item["unknown_profile"]["npc_minipet"]["level"], 0)

    def test_unknown_model_gives_no_fragment_and_no_bound(self):
        record, rows = session()
        for row in rows:
            for entry in row.get("tracks", ()):
                if entry["kind"] == "npc_minipet":
                    entry["model"] = None
        npc = self.run_audit((record, rows))["sessions"][0]["kinds"]["npc_minipet"]
        self.assertEqual((npc["likely_fragments"], npc["at_least"], npc["unknown_model"]), (0, 0, 3))

    def test_decor_readings_are_compared_not_trusted(self):
        props = [dict(x=1.0, y=2.0, file_id=7, model_file_id=901), dict(x=3.0, y=4.0, file_id=7, model_file_id=902),
                 dict(x=5.0, y=6.0, file_id=None, model_file_id=903)]
        native = [dict(x=1.0, y=2.0), dict(x=3.0, y=4.0), dict(x=5.0, y=6.0)]
        good = dict(native=dict(status="ok", count=3, props=native), context=dict(status="ok", count=3, props=props))
        moved = dict(good, native=dict(status="ok", count=3, props=native[:2] + [dict(x=9.0, y=6.0)]))
        failed = dict(good, context=dict(status="error", count=0, props=[]))
        snaps = self.run_audit(decor=(good, moved, failed))["decor"]
        self.assertEqual((snaps[0]["positions_agree"], snaps[0]["file_ids"], snaps[0]["unknown_file_id"],
                          snaps[0]["model_file_ids"]), (True, 1, 1, 3))
        self.assertFalse(snaps[1]["positions_agree"])
        self.assertIsNone(snaps[2]["positions_agree"])  # Not comparable, so not "disagree".

    def test_damaged_input_is_skipped(self):
        report = self.run_audit(ValueError("bad"), session())
        self.assertEqual(report["skipped_inputs"], 1)
        self.assertEqual(len(report["sessions"]), 1)

    def test_cli_prints_counts_only(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            buffer = io.StringIO()
            with mock.patch.object(session_audit, "load_session", return_value=session()), \
                    contextlib.redirect_stdout(buffer):
                code = session_audit.main(["--home", str(home), str(home / "x.json")])
        self.assertEqual(code, 0)
        printed = buffer.getvalue()
        self.assertIn("1 likely fragments (inference)", printed)
        self.assertIn("at least 2 present (lower bound)", printed)
        for secret in (str(MODEL), "900", str(home), "4000", "s" * 16):
            self.assertNotIn(secret, printed)
        printed.encode("ascii")


if __name__ == "__main__":
    unittest.main()
