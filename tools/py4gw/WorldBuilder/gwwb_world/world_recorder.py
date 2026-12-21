"""Start Recording … Stop & Save. One world session at a time, across maps.

The host thread samples and encodes. A single worker owns the disk and
commits rows in groups. Only validated immutable bytes cross threads.
A full queue or a disk error ends the session as partial. Nothing is ever
shared or uploaded from here.
"""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import gc
from pathlib import Path
import threading
import time

from . import world_clock, world_progress, world_props
from .board import _locked
from .visit import MAX_BYTES
from .world_delta import SessionCodec
from .world_schema import IncompleteSample
from .world_store import SessionJournal, canonical, list_sessions, recover

DEFAULT_INTERVAL_MS = 500
GAP_FACTOR = 3              # A sample later than 3 intervals breaks the span.
MAX_PENDING_ROWS = 512      # About 4 minutes at 2 Hz, 25 s at 20 Hz.
MAX_PENDING_BYTES = MAX_BYTES
LOCK_RETRY_S = 2.0          # How often a waiting recorder tries the folder lock again.
BUSY_MESSAGE = ("Another GWWB recorder is using the recordings folder: another game window, "
                "or a previous copy of this widget that is still closing. GWWB keeps trying by itself.")


# Quest log and mission progress are rechecked this often while a span is open (ADR 0007).
PROGRESS_CHECK_MS = 5000

class RecorderBusy(ValueError):
    """Another recorder already owns this session folder. Kept for callers of older versions."""


class SessionWriter:
    """Bounded group commit. push() never blocks the host thread."""

    def __init__(self, journal, pool, *, sync=True):
        self.journal = journal
        self.pool = pool
        self.sync = sync
        self._queue = deque()
        self._lock = threading.Lock()
        self._inflight = None
        self.pending_bytes = 0
        self.submitted = self.durable = 0
        self.rotations = 0
        self.failed = False
        self.peak_depth = 0
        self.slowest_ns = 0

    @property
    def depth(self):
        return self.submitted - self.durable

    def push(self, raw):
        if self.failed or self.depth >= MAX_PENDING_ROWS or self.pending_bytes + len(raw) > MAX_PENDING_BYTES:
            self.failed = True
            raise ValueError("Recording queue full")
        with self._lock:
            self._queue.append(raw)
            self.pending_bytes += len(raw)
        self.submitted += 1
        self.peak_depth = max(self.peak_depth, self.depth)
        if self._inflight is None or self._inflight.done():
            self._inflight = self.pool.submit(self._drain)

    def _drain(self):
        while True:
            with self._lock:
                batch = list(self._queue)
                self._queue.clear()
            if not batch or self.failed:
                return
            started = time.perf_counter_ns()
            try:
                self.rotations += self.journal.append(batch, sync=self.sync)
            except Exception:
                self.failed = True
                return
            self.slowest_ns = max(self.slowest_ns, time.perf_counter_ns() - started)
            with self._lock:
                self.pending_bytes -= sum(len(r) for r in batch)
            self.durable += len(batch)

    def barrier(self, timeout=None, *, on_worker=False):
        """Wait for every pushed row. on_worker: already running on the single worker."""
        if on_worker:
            self._drain()
        else:
            self.pool.submit(self._drain).result(timeout=timeout)
        return not self.failed and self.durable == self.submitted


class WorldRecorder:
    """Owner of one session folder: <home>/sessions/<source>.

    The folder lock is an OS lock, released when its handle closes, including
    after a crash. When another holder still has it (a second game window, or a
    previous copy of the widget the host has not released yet) the recorder
    waits: it shows a notice and tries again every LOCK_RETRY_S, so the user
    never has to restart anything. Recovery and recording need the lock.
    """

    def __init__(self, source, home, *, clock=time.monotonic, interval_ms=DEFAULT_INTERVAL_MS, sync=True):
        self.source = source
        self.root = Path(home) / "sessions" / source.source
        self.root.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self.interval_ms = interval_ms
        self.sync = sync
        self._guard = None
        self._retry_at = None
        self.recovered = self.damaged = 0
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="GWWB-session")
        self.recording = False
        self.saving = None
        self.closed = False
        self.current_map = None
        self.ready = False
        self.message, self.error = "", False
        self.last_saved = None
        self.failure = None
        self.sessions = list_sessions(self.root)
        self._reset()
        self._reset_props()
        self._acquire(collect=True)

    def _reset_props(self):
        # Map decor snapshots of the current or last recording, shown in Details.
        self.props_maps = set()
        self.props_saved = self.props_failed = self.props_count = 0
        self.props_slowest_ms = 0.0
        # Wall-clock records of span starts (ADR 0003). Unknown when not saved.
        self.clock_saved = self.clock_failed = self.clock_unknown = 0
        # Quest log and story progress (ADR 0007): at span start, then on change.
        self.progress_saved = self.progress_failed = 0
        self.progress_slowest_ms = 0.0
        self.progress_here = None
        self._progress_last = None
        self._progress_due = None

    @property
    def locked(self):
        return self._guard is not None

    def _try_lock(self):
        with ExitStack() as stack:
            try:
                stack.enter_context(_locked(self.root / "recorder.lock"))
            except OSError:
                return False
            recovered, damaged = recover(self.root, self.source.source)
            self._guard = stack.pop_all()
        self.recovered += recovered
        self.damaged += damaged
        return True

    def _acquire(self, *, collect=False):
        """Take the folder lock if free. Returns True when this recorder holds it."""
        if self._guard is not None:
            return True
        ok = self._try_lock()
        if not ok and collect:
            # A previous copy of this widget in the same process may be waiting
            # for the garbage collector to close its lock handle.
            gc.collect()
            ok = self._try_lock()
        if ok:
            self._retry_at = None
            self.sessions = list_sessions(self.root)
            if self.message == BUSY_MESSAGE:
                self._notice("")
            return True
        self._retry_at = self.clock() + LOCK_RETRY_S
        self._notice(BUSY_MESSAGE)
        return False

    def _reset(self):
        self.codec = None
        self.journal = self.writer = None
        self.started = None
        self.elapsed = 0
        self.frame_t = None
        self.span_start = None
        self.span_map = None
        self.span_instance = None
        self.visible = {}
        self.sampled = False
        self.last_self = None
        self.self_seq = 0
        self.incomplete = 0
        self.maps_seen = []
        self.slowest_sample_ns = 0
        self.error_backoff = None
        self.source_clock = None

    def _notice(self, message, error=False):
        self.message, self.error = message, error

    # Commands --------------------------------------------------------------

    def start(self):
        if self.closed or self.recording or self.saving:
            return False
        if not self._acquire(collect=True):
            return False
        self._reset()
        self._reset_props()
        self.journal = SessionJournal(self.root, self.source.source)
        self.writer = SessionWriter(self.journal, self.pool, sync=self.sync)
        self.codec = SessionCodec()
        begin = getattr(self.source, "begin_session", None)
        if callable(begin):
            begin()
        # Prefer the host tick clock that also stamps events. Decided once per session.
        source_clock = getattr(self.source, "session_ms", None)
        self.source_clock = source_clock if callable(source_clock) and source_clock() is not None else None
        self.started = self.clock()
        self.recording = True
        self._notice("Recording. Unknown values stay unknown.")
        self.tick()
        return True

    def stop(self):
        """Stop & Save. Seals on the worker. Poll with tick() until saving ends."""
        if not self.recording:
            return False
        now = max(self._now() or 0, self.codec.last_t)
        try:
            if self.codec.span is not None:
                self._emit(self.codec.close_span(now, "stop"))
        except ValueError:
            pass
        self.recording = False
        self._seal("complete")
        return True

    def _seal(self, status):
        writer, journal, codec = self.writer, self.journal, self.codec

        def seal():
            if not writer.barrier(on_worker=True):
                status_final = "partial"
            else:
                status_final = status
            if codec.frames == 0:
                journal.discard()
                return None, status_final
            if writer.failed:
                # The last write may have torn. Recovery will inspect the prefix.
                journal.close()
                return "recover", "partial"
            data = journal.finish(status_final if codec.span is None or status_final == "partial" else "partial",
                                  codec.last_t, codec.summary())
            final = "complete" if b'"status":"complete"' in data else "partial"
            return journal.publish(data, final), final

        self._notice("Saving…")
        self.saving = self.pool.submit(seal)

    def _finish_saving(self):
        future, self.saving = self.saving, None
        try:
            path, status = future.result()
        except Exception:
            self._notice("Save failed. The journal is kept and will be recovered on next start.", True)
            self._reset()
            return
        failure, self.failure = self.failure, None
        if path is None:
            self._notice(failure or "Nothing was recorded. No file kept.", bool(failure))
        elif path == "recover":
            try:
                recovered, damaged = recover(self.root, self.source.source)
                self.recovered += recovered
                self.damaged += damaged
            except OSError:
                pass
            self._notice((failure or "Disk error.") + " The verified part was kept as an incomplete recording.", True)
        else:
            self.last_saved = dict(path=path, status=status)
            if failure:
                self._notice(failure + " The verified part was kept as an incomplete recording.", True)
            else:
                self._notice("Saved locally." if status == "complete" else "Saved as incomplete recording.",
                             status != "complete")
        self._reset()
        self.sessions = list_sessions(self.root)

    # Sampling --------------------------------------------------------------

    def _now(self):
        if self.source_clock is not None:
            value = self.source_clock()
            return value if type(value) is int and value >= 0 else None
        return int((self.clock() - self.started) * 1000)

    def _emit(self, row):
        self.writer.push(canonical(row))

    def _break(self, t, reason):
        if self.codec.span is not None:
            self._emit(self.codec.close_span(max(t, self.codec.last_t), reason))
            self.visible = {}
            self.sampled = False

    def _interrupt(self, message):
        """Disk or queue failure. Keep what is durable as partial."""
        self.recording = False
        self.failure = message
        self._seal("partial")
        self._notice(message, True)

    def tick(self):
        if self.closed:
            return
        if self.saving is not None:
            if self.saving.done():
                self._finish_saving()
            return
        if self._guard is None and self._retry_at is not None and self.clock() >= self._retry_at:
            self._acquire()
        try:
            map_id, instance, ready = self.source.location()
        except Exception:
            map_id, instance, ready = None, None, False
        self.current_map, self.ready = map_id, ready
        if not self.recording:
            return
        if self.writer.failed:
            self._interrupt("Recording stopped: the disk did not keep up. The saved part is incomplete.")
            return
        started = time.perf_counter_ns()
        try:
            self._sample(self._now(), map_id, instance, ready)
        except ValueError:
            if self.writer.failed:
                self._interrupt("Recording stopped: the save queue is full. The saved part is incomplete.")
                return
            raise
        finally:
            self.slowest_sample_ns = max(self.slowest_sample_ns, time.perf_counter_ns() - started)

    def _sample(self, now, map_id, instance, ready):
        codec = self.codec
        if now is None:
            self._break(codec.last_t, "clock")
            return
        if now < codec.last_t:
            self._break(codec.last_t, "clock")
            return
        if codec.span is not None:
            if not ready or map_id is None:
                self._break(now, "loading")
            elif map_id != self.span_map:
                self._break(now, "map_change")
            elif instance is not None and self.span_instance is not None and instance < self.span_instance:
                self._break(now, "instance_reset")
            elif self.frame_t is not None and now - self.frame_t > GAP_FACTOR * self.interval_ms:
                self._break(now, "gap")
        if not ready or map_id is None:
            return
        if self.error_backoff is not None and now < self.error_backoff:
            return
        if codec.span is None:
            self.source.begin_span()
            opened = codec.open_span(now, map_id, instance, self.interval_ms, self.source.capabilities())
            self._emit(opened)
            self.span_start, self.span_map, self.span_instance, self.frame_t = now, map_id, instance, None
            self._snapshot_props(now, map_id, opened["span"])
            self._stamp_clock(now, opened["span"])
            self._progress_last = None
            self._check_progress(now, map_id, opened["span"])
            if map_id not in self.maps_seen:
                self.maps_seen.append(map_id)
        elif self._progress_due is not None and now >= self._progress_due:
            self._check_progress(now, map_id, codec.span_count)
        if self.frame_t is not None and now - self.frame_t < self.interval_ms:
            return
        if now <= codec.last_t and self.frame_t is not None:
            return
        previous = self.frame_t if self.frame_t is not None else -1
        try:
            scene = self.source.capture(now, previous, self.span_start)
            after, after_instance, after_ready = self.source.location()
            if not after_ready or after != map_id:
                raise LookupError
            row = codec.encode(scene)
        except IncompleteSample:
            # Not evidence of an empty world: nothing is written, the span and
            # identity continue, and the read is retried soon. A long run ends
            # the span through the gap rule above.
            self.incomplete += 1
            self.error_backoff = now + max(1, self.interval_ms // 5)
            return
        except LookupError:
            self._break(now, "map_change" if after_ready else "loading")
            return
        except Exception:
            # A failed sample is never written. The span ends: identity cannot be trusted.
            self._break(now, "source_error")
            self.error_backoff = now + self.interval_ms
            return
        self.error_backoff = None
        self._emit(row)
        self.frame_t = now
        if scene["instance_ms"] is not None:
            self.span_instance = scene["instance_ms"]
        self.visible = {}
        self.sampled = True
        for track in scene["tracks"]:
            self.visible[track["kind"]] = self.visible.get(track["kind"], 0) + 1
            if track["kind"] == "self":
                # Read by the mission map layer: the sample as written, nothing more.
                state = track["state"]
                self.last_self = (map_id, now, track["id"], state.get("x"), state.get("y"),
                                  state.get("plane"), self.interval_ms)
                self.self_seq += 1
        self.elapsed = now

    def _snapshot_props(self, t, map_id, span):
        """Map decor, once per map and recording. Never ends the recording."""
        reader = getattr(self.source, "map_props", None)
        if not callable(reader) or map_id in self.props_maps:
            return
        self.props_maps.add(map_id)
        try:
            parts = reader()
            data = world_props.snapshot(map_id, source=self.source.source, session=self.journal.session,
                                        span=span, t_ms=t, parts=parts)
        except Exception:
            self.props_failed += 1
            return
        read_ms = parts.get("read_ms")
        if type(read_ms) is float:
            self.props_slowest_ms = max(self.props_slowest_ms, read_ms)
        counts = [len(parts[name][1]) for name in ("native", "context") if name in parts]
        self.props_count += max(counts, default=0)
        self.pool.submit(world_props.write, self.root, data).add_done_callback(self._props_written)

    def _props_written(self, future):
        if future.exception() is None:
            self.props_saved += 1
        else:
            self.props_failed += 1

    def _stamp_clock(self, t, span):
        """UTC minute of a span start, for the calendar context. Never ends the recording."""
        utc_now = getattr(self.source, "utc_now", None)
        if not callable(utc_now):
            return
        status, utc = world_clock.read(utc_now)
        if status != "system":
            self.clock_unknown += 1
        try:
            data = world_clock.record(source=self.source.source, session=self.journal.session, span=span,
                                      t_ms=t, status=status, utc=utc)
        except ValueError:
            self.clock_failed += 1
            return
        self.pool.submit(world_clock.write, self.root, data).add_done_callback(self._clock_written)

    def _check_progress(self, t, map_id, span):
        """Quest log and mission progress when they differ from the last record of
        this span. Checked every PROGRESS_CHECK_MS. Never ends the recording."""
        reader = getattr(self.source, "progress", None)
        if not callable(reader):
            return
        self._progress_due = t + PROGRESS_CHECK_MS
        try:
            parts, read_ms = reader(map_id)
            self.progress_slowest_ms = max(self.progress_slowest_ms, float(read_ms))
            key = world_progress.content(parts)
            quests = parts.get("quests")
            self.progress_here = sum(1 for q in quests if q.get("here")) if type(quests) is list else None
            if key == self._progress_last:
                return
            data = world_progress.record(source=self.source.source, session=self.journal.session, span=span,
                                         t_ms=t, map_id=map_id, parts=parts)
        except Exception:
            self.progress_failed += 1
            return
        self._progress_last = key
        self.pool.submit(world_progress.write, self.root, data).add_done_callback(self._progress_written)

    def _progress_written(self, future):
        if future.exception() is None:
            self.progress_saved += 1
        else:
            self.progress_failed += 1

    def _clock_written(self, future):
        if future.exception() is None:
            self.clock_saved += 1
        else:
            self.clock_failed += 1

    # State -----------------------------------------------------------------

    def state(self):
        codec = self.codec
        writer = self.writer
        return dict(
            source=self.source.source, recording=self.recording, saving=self.saving is not None,
            current_map=self.current_map, map_name=self._map_name(self.current_map), ready=self.ready,
            elapsed_ms=self.elapsed if self.recording or self.saving is not None else 0,
            frames=codec.frames if codec else 0, tracks=codec.tracks if codec else 0,
            events=codec.events if codec else 0, spans=codec.span_count if codec else 0,
            visible=dict(self.visible), sampled=self.sampled and self.recording,
            maps=list(self.maps_seen),
            unsynced=writer.depth if writer else 0, durable=writer.durable if writer else 0,
            peak_queue=writer.peak_depth if writer else 0,
            slowest_write_ms=(writer.slowest_ns / 1e6) if writer else 0.0,
            slowest_sample_ms=self.slowest_sample_ns / 1e6, interval_ms=self.interval_ms,
            incomplete=self.incomplete,
            recovered=self.recovered, damaged=self.damaged, sessions=len(self.sessions),
            busy=self._guard is None,
            decor_maps=self.props_saved, decor_failed=self.props_failed, decor_props=self.props_count,
            decor_slowest_ms=self.props_slowest_ms,
            clock_spans=self.clock_saved, clock_failed=self.clock_failed, clock_unknown=self.clock_unknown,
            **({} if not callable(getattr(self.source, "progress", None)) else dict(
                quest_records=self.progress_saved, quest_failed=self.progress_failed,
                quest_here=self.progress_here, quest_slowest_ms=self.progress_slowest_ms)),
            last_saved=self.last_saved, message=self.message, error=self.error,
        )

    def _map_name(self, map_id):
        lookup = getattr(self.source, "map_name", None)
        if map_id is None or not callable(lookup):
            return None
        try:
            name = lookup(map_id)
        except Exception:
            return None
        return name if type(name) is str and name.isprintable() and 0 < len(name) <= 128 else None

    def close(self, timeout=5.0):
        """Disable path: stop as partial if needed and wait for the disk."""
        if self.closed:
            return
        if self.recording:
            self.recording = False
            try:
                if self.codec.span is not None:
                    self._emit(self.codec.close_span(max(self._now() or 0, self.codec.last_t), "stop"))
            except ValueError:
                pass
            self._seal("partial")
        if self.saving is not None:
            self.saving.exception(timeout=timeout)
            self._finish_saving()
        self.pool.shutdown(wait=True)
        if self._guard is not None:
            self._guard.close()
            self._guard = None
        self.closed = True
