"""One bounded stream per rich session. Only validated bytes cross threads."""
from collections import deque
from copy import copy
from time import perf_counter_ns, thread_time_ns

from .recovery import _json
from .visit import MAX_BYTES, _require

# At 2 Hz this absorbs up to 16 seconds of transient disk latency. The
# independent byte limit also bounds very large event bursts.
MAX_PENDING = 32


class Writer:
    """The controller produces deltas. Its single-worker executor owns the disk."""

    def __init__(self, journal, pool):
        self.journal = journal
        self.pool = pool
        self.encoder = copy(journal.encoder)
        self.queue = deque()
        self.pending_bytes = self.peak_depth = 0
        self.failed = False
        self.submitted = self.durable = self.elapsed = self.count = 0
        self.has_context = False
        self.slowest = None

    def poll(self):
        while self.queue and self.queue[0][0].done():
            future, size = self.queue.popleft()
            self.pending_bytes -= size
            if future.cancelled() or future.exception() is not None:
                self.failed = True
        return len(self.queue)

    def push(self, frame, budget):
        _require(self.poll() < MAX_PENDING and not self.failed)
        # Snapshot mutable host data on its owner thread, before handing off.
        trial = copy(self.encoder)
        raw = _json(trial.encode(frame))
        size = len(raw) + 1
        _require(size <= budget and self.pending_bytes + size <= MAX_BYTES)
        future = self.pool.submit(self._write, self.submitted, raw, budget, frame["t_ms"], len(frame["entities"]),
                                  bool(frame["quests"] or frame["interactions"]))
        self.submitted += 1
        self.encoder = trial
        self.queue.append((future, size))
        self.peak_depth = max(self.peak_depth, len(self.queue))
        self.pending_bytes += size

    def _write(self, index, raw, budget, elapsed, count, context):
        # A cancelled future never enters this method. The next delta must
        # detect that hole even if the owner has already queued the seal.
        if self.failed or index != self.durable:
            self.failed = True
            return
        started, cpu = perf_counter_ns(), thread_time_ns()
        try:
            _, rotated = self.journal._append_delta(raw, budget)
        except Exception:
            # No later delta may be applied to a different baseline.
            self.failed = True
            return
        self.elapsed = elapsed
        self.count += count
        self.has_context |= context
        self.durable += 1
        duration = perf_counter_ns() - started
        if self.slowest is None or duration > self.slowest["wall_ns"]:
            self.slowest = dict(t_ms=elapsed, wall_ns=duration, cpu_ns=thread_time_ns()-cpu,
                                rotation=rotated)

    def checkpoint(self):
        """For unpaced offline producers only. Never called by the widget."""
        if self.poll() >= MAX_PENDING // 2:
            self.queue[0][0].result(timeout=60)
            self.poll()

    def finish(self, partial):
        """FIFO barrier. Runs on the same single worker after all the writes."""
        if self.durable != self.submitted:
            self.failed = True
        partial = partial or self.failed
        if not self.count:
            if self.failed:
                # The last write may have torn. Let recovery inspect the prefix.
                self.journal.close()
            elif self.has_context:
                self.journal.preserve_context()
            else:
                self.journal.discard()
            return None, partial
        status = "partial" if partial else "complete"
        return self.journal.finish([], self.elapsed, status), partial
