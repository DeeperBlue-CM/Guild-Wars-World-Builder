"""SYN-COLLECT-01: the owner-side collector reads tester folders as untrusted input (ADR 0006)."""

from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
import collect_shared  # noqa: E402
from WorldBuilder.gwwb_world import world_clock, world_progress, world_share  # noqa: E402
from WorldBuilder.gwwb_world.world_store import load_session  # noqa: E402
from test_world_share import Clock, record  # noqa: E402


def tree(root):
    return {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(root).rglob("*")) if p.is_file()}


class CollectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.tester = base / "tester" / "GWWB"
        self.tester.mkdir(parents=True)
        self.drive = base / "Drive"
        self.folder = self.drive / "GWWB" / "tester-A"
        self.folder.mkdir(parents=True)
        self.owner = base / "owner" / "GWWB"
        # One genuine shared recording with a span clock.
        share = world_share.Share(self.tester, clock=Clock(), wall=Clock(time.time() - 60))
        self.addCleanup(share.close)
        share.check(str(self.folder))
        share.agree()
        self.manifest = record(self.tester)
        session = json.loads(self.manifest.read_bytes())["session"]
        _, utc = world_clock.read(time.time)
        world_clock.write(self.tester / "sessions" / "py4gw-reforged", world_clock.record(
            source="py4gw-reforged", session=session, span=1, t_ms=0, status="system", utc=utc))
        world_progress.write(self.tester / "sessions" / "py4gw-reforged", world_progress.record(
            source="py4gw-reforged", session=session, span=1, t_ms=0, map_id=430,
            parts=dict(quest_log="read", active=None, quests=[], missions="unavailable",
                       completed=None, bonus=None, completed_hm=None, bonus_hm=None)))
        for _ in range(10):
            share.tick()
            if share.job is None:
                break
            share.job.result(timeout=10)
        self.assertEqual(share.state()["share_sent"], 1)
        self.contributor = share.settings["contributor"]
        self.dest = self.folder / world_share.LAYOUT / self.contributor

    def run_collect(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = collect_shared.main(["--from", str(self.drive), "--home", str(self.owner)])
        self.assertEqual(code, 0)
        return out.getvalue()

    def collected(self):
        return self.owner / "contributions" / self.contributor / "py4gw-reforged"

    def test_genuine_recording_is_collected_read_only_and_once(self):
        before = tree(self.drive)
        text = self.run_collect()
        self.assertIn("Contributors 1.", text)
        self.assertIn("Recordings new 1, already collected 0, invalid 0, conflicts 0.", text)
        self.assertIn("Span clocks new 1,", text)
        self.assertIn("Quest and progress records new 1, already collected 0, invalid 0,", text)
        copied = self.collected() / "saved" / self.manifest.name
        self.assertEqual(load_session(copied)[0]["status"], "complete")
        self.assertFalse(os.stat(copied).st_mode & stat.S_IWRITE)
        self.assertEqual(tree(self.drive), before, "the collector changed the shared folder")
        again = self.run_collect()
        self.assertIn("Recordings new 0, already collected 1", again)
        # Counts only: no path, contributor, session or long hex id in the output.
        self.assertNotIn(str(self.drive), text)
        self.assertNotIn(self.contributor, text)
        self.assertIsNone(re.search(r"[0-9a-f]{16}", text))
        self.assertFalse(list((self.owner / "contributions").glob(".staging-*")))

    def test_audit_reads_collected_recordings(self):
        import session_audit
        self.run_collect()
        out = io.StringIO()
        with redirect_stdout(out):
            session_audit.main(["--home", str(self.owner), "--contributions"])
        self.assertTrue(out.getvalue().startswith("Sessions 1."), out.getvalue()[:80])

    def test_untrusted_files_are_refused_and_counted(self):
        sessions = self.dest / "sessions"
        forged = b'{"format":"gwwb-session"}'
        (sessions / ("0" * 64 + ".json")).write_bytes(forged)                  # Name is not its hash.
        tampered = json.loads(self.manifest.read_bytes())
        tampered["duration_ms"] += 1
        data = json.dumps(tampered, separators=(",", ":")).encode()
        (sessions / (sha256(data).hexdigest() + ".json")).write_bytes(data)    # Seal no longer matches.
        (sessions / "notes.txt").write_bytes(b"hello")                         # Unknown name.
        big = b"x" * (world_clock.MAX_BYTES + 1)
        (self.dest / "clock" / (sha256(big).hexdigest() + ".json")).write_bytes(big)  # Oversize.
        orphan = world_clock.record(source="py4gw-reforged", session="f" * 32, span=1, t_ms=0,
                                    status="error", utc=None)
        world_clock.write(self.dest, orphan)                                   # No accepted recording.
        bad = b'{"format":"gwwb-progress","version":1}'
        (self.dest / "progress" / (sha256(bad).hexdigest() + ".json")).write_bytes(bad)  # Fields missing.
        (self.folder / world_share.LAYOUT / "not-a-contributor").mkdir()
        text = self.run_collect()
        self.assertIn("Recordings new 1, already collected 0, invalid 2, conflicts 0.", text)
        self.assertIn("without an accepted recording 1.", text)
        self.assertIn("Quest and progress records new 1, already collected 0, invalid 1,", text)
        self.assertIn("Files ignored 2, refused (not a regular file or too large) 1", text)
        names = {p.name for p in self.collected().rglob("*")}
        self.assertNotIn("notes.txt", names)
        self.assertNotIn("0" * 64 + ".json", names)

    def test_a_different_file_under_a_collected_name_is_a_conflict(self):
        self.run_collect()
        target = self.collected() / "saved" / self.manifest.name
        target.chmod(stat.S_IREAD | stat.S_IWRITE)
        target.write_bytes(b"changed locally")
        text = self.run_collect()
        self.assertIn("conflicts 1.", text)
        self.assertEqual(target.read_bytes(), b"changed locally")

    def test_links_are_never_followed(self):
        outside = self.drive.parent / "outside"
        outside.mkdir()
        (outside / world_share.LAYOUT).mkdir()
        made = 0
        try:
            os.symlink(outside, self.drive / "linked", target_is_directory=True)
            made += 1
        except (OSError, NotImplementedError):
            pass
        if os.name == "nt":
            # A junction needs no extra rights on Windows.
            result = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.drive / "junction"), str(outside)],
                                    capture_output=True)
            made += result.returncode == 0
        if not made:
            self.skipTest("No link could be made on this system")
        self.assertEqual(len(collect_shared.find_layouts(self.drive)), 1)

    def test_refuses_the_gwwb_data_folder_as_source(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = collect_shared.main(["--from", str(self.owner / "contributions"), "--home", str(self.owner)])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
