"""One manually started visit at a time. Only the worker accesses the team folder."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import time

from .board import Board, ReservationConflict, _check_path, _locked, _publish, _read
from .recovery import Journal, recover
from .segments import inspect_visit, stage_local
from .visit import MAX_BYTES, encode_visit, save_visit, store_object
from .writer import Writer

SAMPLE_MS = 500
SAMPLE_BUDGET = MAX_BYTES - 512  # Reserve space for the visit envelope.


class SessionBusy(ValueError):
    """Another local controller may already own the journal directory."""


class Controller:
    def __init__(self, provider, directory, board_root, owner, shared=False, clock=time.monotonic,
                 catalog=None, maps=None, *, background=False):
        self.provider = provider
        self.clock = clock
        self.root = Path(board_root)
        self.owner = owner
        self.directory = Path(directory)
        self.source = provider.source
        self.background = background
        self.writer = None
        self.last_write = None
        self.slowest_sample = None
        self.source_clock = None
        self.wall_sample = None
        self.shared = shared
        self.catalog = catalog if catalog is not None else []
        self.maps = maps
        self.jobs = {}
        self.generations = {}
        self.pending_generation = None
        self.frames = 0
        self.event_count = 0
        self.has_context = False
        self.names = {}
        self._local_names = {}
        self.partial = False
        self.current_map = None
        self.active = self.pending = self.payload = None
        self.samples = []
        self.count = self.size = self.elapsed = 0
        self.message, self.error = "", False
        self.request = self.journal = self.pending_path = None
        self.closed = False
        self.directory.mkdir(parents=True, exist_ok=True)
        with ExitStack() as stack:
            try:
                stack.enter_context(_locked(self.directory / "session.lock"))
            except OSError:
                raise SessionBusy("Local session lock unavailable") from None
            self.recovered, self.damaged_journals = recover(self.directory, self.source)
            self.context_only = len(list((self.directory / "journal").glob("*.context")))
            self.conflicts = len(list((self.directory / "conflicts").glob("*.json")))
            self._restore()
            self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="GWWB-files")
            self._queue("refresh")
            self.session = stack.pop_all()

    def _restore(self):
        # Never route a saved visit to a different source or destination after restart.
        self.damaged_pending = 0
        root = self.directory / "pending"
        if not _check_path(root, directory=True):
            return
        for path in sorted(root.glob("*.json")):
            try:
                data = _read(path, MAX_BYTES)
                if not data or path.stem != sha256(data).hexdigest():
                    raise ValueError("Damaged pending visit")
                record = inspect_visit(data, root)
                token = _read(path.with_suffix(".reservation"), 64)
                if token is not None and (len(token) != 64 or
                                          any(c not in b"0123456789abcdef" for c in token)):
                    raise ValueError("Invalid reservation generation")
                if record["source"] != self.source:
                    raise ValueError("Unexpected pending source")
            except (TypeError, ValueError, RecursionError, OverflowError):
                # Exclude only the suspect file. Preserve the bytes in place for review.
                self.damaged_pending += 1
                continue
            if self.pending is None:
                job = tuple(record[key] for key in ("map_id", "category", "context", "slot"))
                self.pending, self.payload, self.pending_path = job, data, path
                self.pending_generation = token.decode("ascii") if token else None
                self._notice("Visite locale retrouvée. Réessayez le dépôt.")

    def _notice(self, message, error=False):
        self.message, self.error = message, error

    def state(self):
        durable = self.writer.durable if self.writer else self.frames
        write = self.writer.slowest if self.writer else (self.last_write or {}).get("slowest")
        return dict(
            jobs=self.jobs, names=self.names, current_map=self.current_map, source=self.source,
            shared=self.shared, partial=self.partial, working=bool(self.request),
            recovered=self.recovered, damaged_journals=self.damaged_journals, conflicts=self.conflicts,
            damaged_pending=self.damaged_pending,
            can_build_atlas=self._can_build_atlas(),
            active=self.active, pending=self.pending, samples=self.frames,
            rich=bool(self.journal and self.journal.encoder), events=self.event_count,
            unsynced=max(0, self.frames - durable), durable=durable,
            slowest_sample=self.slowest_sample, slowest_write=write,
            segment=1 + (len(self.journal.segments) if self.journal else 0),
            context_only=self.context_only,
            capability_warning=getattr(self.provider, "capability_warning", ""),
            profile_summary=getattr(self.provider, "profile_summary", ""),
            profile_detail=getattr(self.provider, "profile_detail", None) if self.active and self.frames else None,
            sample_bytes=self.journal.encoded_size if self.writer else self.size, sample_budget=SAMPLE_BUDGET,
            observations=self.count, elapsed_ms=self.elapsed, message=self.message, error=self.error,
        )

    def _can_build_atlas(self):
        return (not self.request and not self.pending and not self.active
                and "submitted" in self.jobs.values())

    def _work(self, action, job, payload, expected):
        # Never call Py4GW or the UI from this worker.
        if action == "atlas":
            from .atlas import build_board
            self.directory.mkdir(parents=True, exist_ok=True)
            options = {"private_names": payload} if payload else {}
            build_board(self.root, self.source, self.directory / "Atlas.html", self.catalog,
                        maps=self.maps if self.maps and self.maps.exists() else None, **options)
            return None
        board = Board(self.root, self.owner, self.source, expected=expected,
                      segments=self.directory / "pending")
        if action == "claim":
            board.claim(job)
        elif action == "release":
            board.release(job)
        elif action == "submit":
            board.submit(job, payload)
            return None
        try:
            return board.snapshot()
        except (ValueError, OSError):
            if action in ("claim", "release"):
                return None  # The mutation succeeded, the following read did not.
            raise

    def _discard_journal(self):
        if self.journal:
            self.journal.discard()
            self.journal = None

    def _persist(self):
        if self.pending_path is None:
            self.pending_path = self._stage_pending(self.payload, self.pending_generation,
                                                    self.pending, self.journal)
        self._discard_journal()

    def _stage_pending(self, payload, generation, job, journal):
        root = self.directory / "pending"
        root.mkdir(exist_ok=True)
        _check_path(root, directory=True)
        token = root / (sha256(payload).hexdigest() + ".reservation")
        if generation is not None:
            expected = generation.encode("ascii")
            previous = _read(token, 64)
            if previous is not None and previous != expected:
                # A crash can strand a sidecar before the visit is published.
                # The local session lock excludes another queue writer.
                if _check_path(token.with_suffix(".json")):
                    raise ValueError("Conflicting local reservation")
                token.unlink()
                previous = None
            if previous is None:
                _publish(token, expected)
        if journal and (journal.segments or journal.encoder):
            stage_local(payload, journal.path.parent, root, job, self.source, "complete")
            return store_object(root, payload, ".json")
        return save_visit(root, payload)

    def _submit(self):
        try:
            self._persist()
        except (OSError, ValueError):
            self._notice("Sauvegarde locale impossible. Vérifiez le disque et réessayez avant de fermer.", True)
            return
        self._queue("submit", self.pending)

    def _finish_submission(self, conflict=None):
        destination = "conflicts" if conflict else "archive"
        try:
            target = self.directory / destination
            ids = stage_local(self.payload, self.pending_path.parent, target, self.pending, self.source, "complete")
            if ids:
                store_object(target, self.payload, ".json")
            else:
                save_visit(target, self.payload)
            self.pending_path.unlink(missing_ok=True)
        except (OSError, ValueError):
            self._notice("Classement local impossible. Vérifiez le disque puis réessayez.", True)
            return
        # The archive is durable and the pending manifest is gone. A locked
        # sidecar cannot turn the confirmed result back into a pending visit.
        leftovers = False
        files = [self.pending_path.with_suffix(".reservation")]
        files.extend(self.pending_path.parent / (key + ".gws") for key in ids)
        for path in files:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                leftovers = True
        job = self.pending
        self.pending = self.payload = self.pending_path = None
        self.pending_generation = None
        self._restore()
        self.jobs = self.jobs.copy()
        if conflict:
            if conflict.state in (None, "mine"):
                self.generations.pop(job, None)
                self.jobs.pop(job, None)
            else:
                self.jobs[job] = conflict.state
            self.conflicts = len(list((self.directory / "conflicts").glob("*.json")))
            self._notice("Conflit de dépôt. Copie locale conservée dans conflicts. Actualisez le plan.", True)
        else:
            self.jobs[job] = "submitted"
            self._notice("Visite déposée. La validation reste à faire.")
        if leftovers:
            self._notice(self.message + " Fichiers résiduels à vérifier dans pending.", True)

    def _queue(self, action, job=None):
        expected = self.pending_generation if action == "submit" else self.generations.get(job)
        payload = self._local_names.copy() if action == "atlas" else self.payload
        self.request = action, self.pool.submit(self._work, action, job, payload, expected)
        if action == "atlas":
            self._notice("Préparation de l’atlas hors ligne…")
        else:
            self._notice("Enregistrement et dépôt…" if action == "submit" else "Mise à jour du plan…")

    def _seal(self, partial):
        if self.active:
            self.pending, self.active = self.active, None
            self.pending_generation = self.generations.get(self.pending)
        self.partial = partial
        self.request = "seal", self.pool.submit(self._seal_local, self.writer, partial,
                                                 self.pending_generation)
        self._notice("Visite interrompue. Sauvegarde locale en cours." if partial
                     else "Synchronisation des dernières mesures…", partial)

    def _seal_local(self, writer, partial, generation):
        # No controller state is changed by this task. The local lock remains
        # held until the owner consumes this result, including on disable.
        data, partial = writer.finish(partial)
        path = None
        if data and partial:
            target = self.directory / "partial"
            stage_local(data, writer.journal.path.parent, target, writer.journal.job,
                        self.source, "partial")
            save_visit(target, data, segmented=True)
            writer.journal.discard()
        elif data:
            path = self._stage_pending(data, generation, writer.journal.job, writer.journal)
        return data, partial, path

    def _sealed(self, future, closing):
        try:
            data, partial, path = future.result()
        except Exception:
            self._notice("Clôture locale impossible. Vérifiez le disque et réessayez.", True)
            return
        writer = self.writer
        self.last_write = dict(durable=writer.durable, pending=self.frames - writer.durable,
                               peak_depth=writer.peak_depth, slowest=writer.slowest)
        self.writer = None
        self._reset()
        if partial or data is None:
            self.journal = self.pending = self.pending_generation = None
            self.partial = False
            if writer.has_context and not writer.count and not writer.failed:
                self.context_only += 1
            if writer.failed:
                self._notice(f"Erreur disque. {writer.durable} mesures synchronisées. "
                             "Fin incertaine, aucun dépôt. Vérifiez le journal.", True)
            else:
                self._notice("Visite interrompue sans dépôt. Réservation conservée." if partial
                             else "Visite vide annulée. Réservation conservée.", partial)
            return
        self.payload, self.pending_path = data, path
        if self.source == "py4gw-reforged" and getattr(self.provider, "local_names", False):
            names = self.provider.local_labels()
            if names:
                # Session-private display data. Never copy to the journal or board.
                self._local_names[sha256(data).hexdigest()] = names
                if len(self._local_names) > 32:
                    del self._local_names[next(iter(self._local_names))]
        if not closing:
            self._submit()

    def _poll(self, *, closing=False):
        if not self.request or not self.request[1].done():
            return
        action, future = self.request
        self.request = None
        if action == "seal":
            self._sealed(future, closing)
            return
        try:
            jobs = future.result()
        except Exception as error:
            if action == "submit" and isinstance(error, ReservationConflict):
                self._finish_submission(error)
            elif action == "atlas":
                self._notice("Atlas indisponible. Vérifiez le plan, les visites, les fonds de carte et le disque.", True)
            elif action == "submit":
                self._notice("Dépôt impossible. Vérifiez le disque, la réservation et le dossier. Réessayez.", True)
            else:
                self.jobs, self.generations = {}, {}
                self._notice("Plan indisponible ou visite déjà réservée. Actualisez le plan.", True)
            return
        if action == "atlas":
            self._notice(f"Atlas prêt dans GWWB · visits/{self.source}/{self.directory.name}/Atlas.html")
        elif action == "submit":
            self._finish_submission()
        elif jobs is None:
            self.jobs, self.generations = {}, {}
            kind = "Réservation effectuée" if action == "claim" else "Visite libérée"
            self._notice(kind + ". Lecture du plan impossible, actualisez.", True)
        else:
            self.jobs, self.generations = jobs
            if self.source == "py4gw-reforged":
                self.names = self.provider.map_names({job[0] for job in self.jobs})
            self._notice("Dépôt à reprendre." if self.pending else "")

    def command(self, action, job=None):
        if self.closed or self.request:
            return
        if self.pending:
            if action == "retry":
                if self.writer:
                    self._seal(self.partial)
                elif self.partial:
                    self._save_partial()
                else:
                    self._submit()
            return
        if self.active:
            if self.writer and ((action == "stop" and self.count) or
                                (action == "cancel" and not self.count)):
                self._seal(False)
                return
            if action == "stop" and self.count:
                if self.journal.segments or self.journal.encoder:
                    data = self.journal.finish(self.samples, self.elapsed, "complete")
                else:
                    data = encode_visit(self.active, self.source, self.elapsed, self.samples)
                self.payload, self.pending = data, self.active
                self.pending_generation = self.generations.get(self.active)
                self._reset()
                self._submit()
            elif action == "cancel" and not self.count:
                self._close_empty()
                self._reset()
                self._notice("Visite vide annulée. La réservation est conservée.")
            return
        if action == "refresh":
            self._queue(action)
        elif action == "atlas" and self._can_build_atlas():
            self._queue(action)
        elif action == "claim" and self.jobs.get(job) == "open":
            self._queue(action, job)
        elif self.jobs.get(job) == "mine":
            if action == "release":
                self._queue(action, job)
            elif action == "start":
                if self.source != "synthetic" and self.current_map != job[0]:
                    self._notice("Carte incorrecte ou indisponible.", True)
                    return
                rich = (job[1] in ("enemy", "npc")
                        and callable(getattr(self.provider, "capture", None)))
                self.journal = Journal(self.directory, job, self.source, rich=rich)
                try:
                    self.provider.begin()
                except Exception:
                    self._discard_journal()
                    raise
                self.writer = Writer(self.journal, self.pool) if self.background and rich else None
                self.last_write = self.slowest_sample = None
                self.source_clock = None
                self.wall_sample = None
                if rich and self.source == "py4gw-reforged":
                    clock = getattr(getattr(self.provider, "events", None), "elapsed_ms", None)
                    if callable(clock) and clock() is not None:
                        self.source_clock = clock
                self.active = job
                self.started = self.clock()
                self.uptime = None
                self._notice("Échantillonnage ponctuel. Les absences restent inconnues.")

    def _reset(self):
        self.active = None
        self.samples = []
        self.count = self.size = self.elapsed = 0
        self.frames = 0
        self.event_count = 0
        self.has_context = False

    def _close_empty(self):
        if self.has_context:
            self.journal.preserve_context()
            self.context_only += 1
            self.journal = None
        else:
            self._discard_journal()

    def _interrupt(self):
        # A partial visit must never count as a submission.
        if self.writer:
            self._seal(True)
            return
        if self.count:
            self.pending, self.partial, self.active = self.active, True, None
            self._save_partial()
        else:
            self._close_empty()
            self._reset()
            self._notice("Visite vide interrompue. Réservation conservée.", True)

    def _save_partial(self):
        target = self.directory / "partial"
        self.payload = self.journal.finish(self.samples, self.elapsed, "partial")
        stage_local(self.payload, self.journal.path.parent, target, self.pending, self.source, "partial")
        save_visit(target, self.payload, segmented=True)
        self._discard_journal()
        self._reset()
        self.pending = self.payload = None
        self.partial = False
        self._notice("Visite interrompue sans dépôt. Réservation conservée. Vérifiez la carte et la source.", True)

    def tick(self):
        if self.closed:
            return
        self._poll()
        if not self.active:
            self._sample()
            return
        started, cpu = time.perf_counter_ns(), time.thread_time_ns()
        self._phase = "carte et horloge"
        spans = []
        self._mark = started
        self._spans = spans
        try:
            self._sample()
        finally:
            self._phase_end(None)
            duration = self._mark - started
            if self.slowest_sample is None or duration > self.slowest_sample["wall_ns"]:
                self.slowest_sample = dict(wall_ns=duration, cpu_ns=time.thread_time_ns()-cpu,
                                           phase=max(spans, key=lambda span: span[1])[0],
                                           spans=spans, t_ms=self.elapsed)

    def _phase_end(self, following):
        end = time.perf_counter_ns()
        self._spans.append((self._phase, end - self._mark))
        self._mark, self._phase = end, following

    def _sample(self):
        try:
            self.current_map, uptime = self.provider.location()
        except Exception:
            self.current_map, uptime = None, None
        if not self.active:
            return
        wall = int((self.clock() - self.started) * 1000)
        if self.writer:
            self.writer.poll()
            if self.writer.failed:
                self._interrupt()
                return
        elapsed = self.source_clock() if self.source_clock else wall
        if (elapsed is None or elapsed < self.elapsed or
                (self.wall_sample is not None and wall - self.wall_sample > 3 * SAMPLE_MS)):
            self._interrupt()
            return
        if self.source != "synthetic":
            if (self.current_map != self.active[0] or uptime is None
                    or (self.uptime is not None and uptime < self.uptime)):
                self._interrupt()
                return
            self.uptime = uptime
        if self.frames and elapsed - self.elapsed < SAMPLE_MS:
            return
        if self.frames and elapsed - self.elapsed > 3 * SAMPLE_MS:
            self._interrupt()
            return
        if self.journal.encoder:
            try:
                self._phase_end("lecture de la source")
                frame = self.provider.capture(self.active[1], elapsed)
                if frame["t_ms"] != elapsed:
                    raise ValueError("Unexpected frame time")
                if self.source != "synthetic":
                    self._phase_end("contrôle de carte")
                    after, now = self.provider.location()
                    self.current_map = after
                    if after != self.active[0] or now is None or now < self.uptime:
                        raise ValueError("Map transition during rich sample")
                    self.uptime = now
                self._phase_end("encodage et mise en file" if self.writer else "écriture directe")
                if self.writer:
                    self.writer.push(frame, SAMPLE_BUDGET)
                else:
                    size, rotated = self.journal.append_frame(frame, SAMPLE_BUDGET)
                    self.size = size if rotated else self.size + size
            except Exception:
                self._interrupt()
                self._notice("Visite enrichie interrompue. Vérifiez la source et le disque. Aucun dépôt.", True)
                return
            self.wall_sample = wall
            self.frames += 1
            self.count += len(frame["entities"])
            self.event_count += len(frame["window"]["events"]) + len(frame["interactions"]) + len(frame["quests"])
            self.has_context |= bool(frame["quests"] or frame["interactions"])
            self.elapsed = elapsed
            return
        self._phase_end("lecture classique")
        try:
            observations = self.provider.sample(self.active[1])
            quests, dialogue = self.provider.context(self.active[1])
            if self.source != "synthetic":
                after, now = self.provider.location()
                self.current_map = after
                if after != self.active[0] or now is None or now < self.uptime:
                    raise ValueError("Map transition during sample")
                self.uptime = now
            sample = dict(t_ms=elapsed, observations=observations, quests=quests, dialogue=dialogue)
            size = len(json.dumps(sample, separators=(",", ":"), allow_nan=False)) + 1
        except Exception:
            self._interrupt()
            return
        self._phase_end("écriture directe")
        if size > SAMPLE_BUDGET:
            has_data = bool(self.count)
            self._interrupt()
            self._notice("Limite de taille atteinte. " +
                         ("Partiel conservé." if has_data else "Aucune observation enregistrée.") +
                         " Aucun dépôt. Réservation conservée.", True)
            return
        if self.samples and (self.size + size > SAMPLE_BUDGET or
                             self.journal.offset + size + 72 > MAX_BYTES):
            try:
                self.journal.rotate(self.samples)
            except (OSError, ValueError):
                self._interrupt()
                return
            self.samples = []
            self.size = 0
        try:
            self.journal.append(sample, self.elapsed)
        except (ValueError, TypeError, RecursionError, OverflowError):
            self._interrupt()
            return
        except OSError:
            # Validation succeeded. Include the unsynced sample in the local rescue
            # attempt, but never offer an interrupted session for submission.
            self.samples.append(sample)
            self.count += len(observations)
            self.elapsed = elapsed
            self._interrupt()
            self._notice("Erreur du journal. Visite interrompue sans dépôt. Vérifiez le disque.", True)
            return
        self.size += size
        self.frames += 1
        self.has_context |= bool(quests or dialogue)
        self.samples.append(sample)
        self.count += len(observations)
        self.elapsed = elapsed

    def close(self):
        if self.closed:
            return
        if self.active:
            self._interrupt()
        if self.writer:
            if not self.request:
                self._seal(self.partial)
            # Never release the local session lock while a disk task owns it.
            # A timeout keeps the controller available for a later retry.
            self.request[1].exception(timeout=1.5)
            self._poll(closing=True)
            if self.writer:
                raise ValueError("Local journal still pending")
        if self.request and self.request[0] == "submit":
            self._poll()  # Completed futures only. Otherwise keep pending for an explicit retry.
        if self.partial:
            self._save_partial()
        elif self.pending:
            self._persist()
        self.pool.shutdown(wait=False)
        self.session.close()
        self.closed = True
