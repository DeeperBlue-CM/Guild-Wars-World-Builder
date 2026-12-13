"""SYN-WRITER-F-01 · force slow and interrupted storage without real-time sleeps."""
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from test_delta import Controller, RichSynthetic, JOB, SOURCE, frames, read, rich_demo
from WorldBuilder.gwwb_world import writer


class WriterTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = self.root / "plan"
        self.plan.mkdir()
        rich_demo.plan(self.plan, [JOB])
        self.now = 0
        self.c = Controller(RichSynthetic(), self.root / "private", self.plan, "a" * 32,
                            clock=lambda: self.now, background=True)
        self.addCleanup(self.c.close)
        self.settle()
        self.c.command("claim", JOB)
        self.settle()
        self.c.command("start", JOB)
        self.assertEqual(self.c.active, JOB)

    def settle(self):
        while self.c.request:
            self.c.request[1].exception(timeout=15)
            self.c._poll()

    def hold_first(self):
        entered, release = Event(), Event()
        append = self.c.journal._append_delta

        def write(*args):
            entered.set()
            if not release.wait(10):
                raise TimeoutError
            return append(*args)

        gate = patch.object(self.c.journal, "_append_delta", side_effect=write)
        gate.start()
        self.addCleanup(gate.stop)
        self.addCleanup(release.set)
        self.c.tick()
        self.assertTrue(entered.wait(5))
        return release

    def assert_partial(self, n):
        partial, = (self.c.directory / "partial").glob("*.json")
        self.assertEqual(read(partial, True)["rich"], frames(n))
        self.assertFalse(list((self.plan / SOURCE).glob("*.json")))

    def test_fifo_and_barrier(self):
        release = self.hold_first()
        for i in range(1, 21):
            self.now = i / 2
            self.c.tick()
        state = self.c.state()
        self.assertEqual((state["unsynced"], state["durable"]), (21, 0))
        self.c.command("stop")
        self.assertEqual(self.c.request[0], "seal")
        self.assertFalse(list((self.plan / SOURCE).glob("*.json")))
        release.set()
        self.settle()
        self.assertEqual(self.c.last_write["durable"], 21)
        self.assertEqual(self.c.jobs[JOB], "submitted")
        path, = (self.plan / SOURCE).glob("*.json")
        self.assertEqual(read(path)["rich"], frames(21))

    def test_overflow_is_partial(self):
        with patch.object(writer, "MAX_PENDING", 2):
            release = self.hold_first()
            for self.now in (0.5, 1):
                self.c.tick()
            self.assertTrue(self.c.partial)
            release.set()
            self.settle()
        self.assert_partial(2)

    def test_error_at_stop_does_not_skip_to_later_deltas(self):
        release = self.hold_first()
        for self.now in (0.5, 1):
            self.c.tick()
        self.c.command("stop")
        with patch.object(self.c.journal, "_append_delta", side_effect=OSError) as write:
            release.set()
            self.settle()
            write.assert_called_once()
        self.assert_partial(1)
        self.assertEqual(self.c.last_write["pending"], 2)

    def test_close_during_recording(self):
        self.c.tick()
        self.c.close()
        self.assert_partial(1)

    def test_staging_failure_and_retry_use_same_durable_frames(self):
        self.c.tick()
        with patch.object(self.c, "_stage_pending", side_effect=OSError):
            self.c.command("stop")
            self.settle()
        self.assertEqual(self.c.pending, JOB)
        self.assertTrue(self.c.error)
        self.assertFalse(list((self.plan / SOURCE).glob("*.json")))
        self.c.command("retry")
        self.settle()
        path, = (self.plan / SOURCE).glob("*.json")
        self.assertEqual(read(path)["rich"], frames(1))
