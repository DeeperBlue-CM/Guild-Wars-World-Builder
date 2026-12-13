"""SYN-INTEGRITY-H-01. Exercise only temporary synthetic visits."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from test_delta import JOB, SOURCE, Journal, frames, inspect_visit, recover, rich_demo, visit_backup
from WorldBuilder.gwwb_world.rich_source import RichSynthetic
from WorldBuilder.gwwb_world.writer import Writer


def classic(t):
    observation = dict(local_id=1, model_id=None, x=1, y=2, z=None, plane=0, dialogue_ref=None)
    return dict(t_ms=t, observations=[observation], quests=None, dialogue=None)


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def journal(self, rich=False):
        journal = Journal(self.root, JOB, SOURCE, rich=rich)
        self.addCleanup(journal.close)
        return journal

    def test_cancelled_write_at_stop_cannot_splice_or_certify_a_prefix(self):
        for missing in (1, 2):
            with self.subTest(missing=missing), ThreadPoolExecutor(1) as pool:
                journal = self.journal(rich=True)
                writer = Writer(journal, pool)
                gate = Event()
                pool.submit(gate.wait, 10)
                try:
                    for frame in frames(3):
                        writer.push(frame, 5000)
                    seal = pool.submit(writer.finish, False)
                    self.assertTrue(writer.queue[missing][0].cancel())
                finally:
                    gate.set()
                data, partial = seal.result(10)
                self.assertTrue(writer.failed and partial)
                self.assertEqual(writer.durable, missing)
                result = inspect_visit(data, journal.path.parent, collect=True, allow_partial=True)
                self.assertEqual(result["status"], "partial")
                self.assertEqual(result["rich"], frames(missing))

    def test_classic_finish_preserves_validated_bytes_after_host_reuses_objects(self):
        journal = self.journal()
        sample = classic(0)
        journal.append(sample, 0)
        sample["observations"][0]["x"] = 42
        data = journal.finish([sample], 0, "complete")
        result = inspect_visit(data, journal.path.parent, collect=True)
        self.assertEqual(result["samples"], [classic(0)])

    def test_classic_sync_failure_rescues_last_sample_only_as_partial(self):
        journal = self.journal()
        first, last = classic(0), classic(500)
        journal.append(first, 0)
        journal.rotate([first])
        with patch("os.fsync", side_effect=OSError), self.assertRaises(OSError):
            journal.append(last, 0)
        last["observations"][0]["x"] = 42
        with self.assertRaises(ValueError):
            journal.finish([last], 500, "complete")
        data = journal.finish([last], 500, "partial")
        result = inspect_visit(data, journal.path.parent, collect=True, allow_partial=True)
        self.assertEqual(result["samples"], [classic(0), classic(500)])

    def test_missing_segment_preserves_original_journal_and_stops_before_gap(self):
        journal = self.journal(rich=True)
        source = frames(4)
        for frame in source:
            journal.append_frame(frame, 5000)
            journal.rotate(journal.encoded)
        journal.close()
        original = journal.path.read_bytes()
        (journal.path.parent / (journal.segments[1] + ".gws")).unlink()
        self.assertEqual(recover(self.root, SOURCE), (1, 1))
        damaged, = journal.path.parent.glob("*.damaged")
        self.assertEqual(damaged.read_bytes(), original)
        partial, = (self.root / "partial").glob("*.json")
        result = inspect_visit(partial.read_bytes(), partial.parent, collect=True, allow_partial=True)
        self.assertEqual(result["rich"], source[:1])
        self.assertEqual(recover(self.root, SOURCE), (0, 0))

    def test_changed_staged_segment_blocks_both_markers_and_allows_retry(self):
        board, backup, restored = (self.root / name for name in ("board", "backup", "restored"))
        board.mkdir()
        rich_demo.plan(board, [JOB])
        rich_demo.record(board, JOB, RichSynthetic(), 3)
        publish = visit_backup._publish
        markers = []

        def corrupt(path, data):
            publish(path, data)
            if path.name in ("manifest.json", "plan.json"):
                markers.append(path.name)
            elif path.suffix == ".json":
                next(path.parent.glob("*.gws")).write_bytes(b"torn")

        with patch.object(visit_backup, "_publish", corrupt), self.assertRaises(ValueError):
            visit_backup.create(board, backup)
        self.assertFalse(backup.exists())
        digest = visit_backup.create(board, backup)
        with patch.object(visit_backup, "_publish", corrupt), self.assertRaises(ValueError):
            visit_backup.restore(backup, restored, digest)
        self.assertFalse(restored.exists())
        self.assertEqual(markers, [])
        self.assertEqual(visit_backup.restore(backup, restored, digest), 1)
