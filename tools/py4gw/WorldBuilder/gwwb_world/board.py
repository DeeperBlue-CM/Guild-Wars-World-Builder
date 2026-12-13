"""Cooperative visits on one directly shared filesystem, with trusted writers.

The OS lock lasts one mutation. The claim outlives the process and has no
timeout. A validated visit is final. Asynchronous folder replicas cannot
provide the shared locks and atomic publication this protocol requires.
"""

from contextlib import contextmanager
from functools import wraps
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile

from .visit import CATEGORIES, MAX_BYTES
from .segments import inspect_visit, transfer


_UNBOUND = object()  # Legacy synchronous callers only. Explicit None fails closed.
_CLAIM_BYTES = 100  # v2:<128-bit nonce>:<HMAC-SHA256>, all lowercase hex
_FILE_ERRORS = (OSError, ValueError, TypeError, RecursionError, OverflowError)


class BoardError(ValueError):
    """Public error messages must not echo input, credentials or paths."""


class ReservationConflict(BoardError):
    """Verified plan or job state prevents a retry of the same submission."""

    def __init__(self, state):
        super().__init__("Reservation no longer available for this visit")
        self.state = state


def _neutral_errors(operation):
    @wraps(operation)
    def call(*args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except BoardError:
            raise
        except _FILE_ERRORS:
            raise BoardError("Cannot verify shared files or acquire the lock") from None
    return call


def _check_job(job):
    if type(job) is tuple and len(job) == 4:
        map_id, category, context, slot = job
        if (type(category) is str and category in CATEGORIES
                and all(type(n) is int and 1 <= n <= 2147483647 for n in (map_id, context, slot))):
            return job
    raise BoardError("Invalid job")


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise BoardError("Duplicate key in plan")
    return result


def _check_path(path, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise BoardError("Unexpected shared file type")
    return True


def _read(path, limit):
    if not _check_path(path):
        return None
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise BoardError("Shared file exceeds size limit")
    return data


def _plan(path):
    raw = _read(path, 1024 * 1024)
    if not raw:
        raise BoardError("Missing or empty plan")
    plan = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_keys)
    if (type(plan) is not dict or set(plan) != {"version", "jobs"}
            or type(plan["version"]) is not int or plan["version"] != 1
            or type(plan["jobs"]) is not list):
        raise BoardError("Invalid plan")
    jobs = {}
    keys = ("map_id", "category", "context", "slot")
    for row in plan["jobs"]:
        if type(row) is not dict or set(row) != set(keys):
            raise BoardError("Invalid plan entry")
        job = _check_job(tuple(row[k] for k in keys))
        if job in jobs:
            raise BoardError("Duplicate job")
        jobs[job] = None
    return jobs


@contextmanager
def _locked(path):
    # Never unlink the lock file. Competing clients must lock the same inode.
    # Closing the descriptor releases the lock, including after process death.
    _check_path(path)
    with path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def _publish(path, data):
    # A crash can leave an inert .part file, never a partial claim or result.
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False)
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        if os.name == "nt":
            os.rename(tmp.name, path)  # On Windows rename refuses existing destinations.
        else:
            os.link(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


class Board:
    @_neutral_errors
    def __init__(self, root: Path, owner: str, source: str, *, expected=_UNBOUND, segments=None):
        if type(owner) is not str or not re.fullmatch("[0-9a-f]{32}", owner):
            raise BoardError("Invalid local key")
        if type(source) is not str or source not in ("synthetic", "py4gw-reforged"):
            raise BoardError("Unknown source")
        if expected is not _UNBOUND and expected is not None and (
                type(expected) is not str or not re.fullmatch("[0-9a-f]{64}", expected)):
            raise BoardError("Invalid reservation generation")
        self._expected = expected
        self._segments = segments
        self._key = bytes.fromhex(owner)
        self._source = source
        self._root = Path(root).resolve(strict=True)
        self._directory = self._root / source
        self._jobs()

    def _jobs(self):
        _check_path(self._directory, directory=True)
        return _plan(self._root / "plan.json")

    def _base(self, job):
        return self._directory / "-".join(map(str, job))

    def _marker(self, base, nonce=None):
        # Missing nonce reproduces a legacy v1 claim. New claims always have a
        # fresh nonce, even if a single owner releases and reclaims the same job.
        message = (self._source + "/" + base.name).encode("ascii")
        prefix = b"" if nonce is None else b"v2:" + nonce + b":"
        return prefix + hmac.digest(self._key, prefix + message, "sha256").hex().encode("ascii")

    def _visit(self, job, data):
        if type(data) is not bytes or not 0 < len(data) <= MAX_BYTES:
            raise BoardError("Invalid visit size or type")
        inspect_visit(data, self._directory, job, self._source)

    def _state(self, job):
        base = self._base(job)
        marker = _read(base.with_suffix(".claim"), _CLAIM_BYTES)
        visit = _read(base.with_suffix(".json"), MAX_BYTES)
        if visit is not None:
            self._visit(job, visit)
        if marker is None:
            return "open", visit, None
        match = re.fullmatch(rb"(?:v2:([0-9a-f]{32}):)?[0-9a-f]{64}", marker)
        if not match:
            raise BoardError("Damaged claim requires review")
        if hmac.compare_digest(marker, self._marker(base, match[1])):
            return "mine", visit, sha256(marker).hexdigest()
        return "busy", visit, None

    def _snapshot(self, strict):
        result, generations = {}, {}
        for job in self._jobs():
            try:
                state, visit, generation = self._state(job)
            except _FILE_ERRORS:
                if strict:
                    raise
                result[job] = "damaged"
                continue
            result[job] = "submitted" if visit is not None else state
            if generation is not None:
                generations[job] = generation
        return result, generations

    @_neutral_errors
    def snapshot(self):
        """Return job states and local claim generations from the same reads.

        A broken mission stays unavailable. An invalid plan still fails globally.
        For delayed release/submit, bind expected=generations.get(job) before
        queueing. Never refresh the token in an already queued worker.
        """
        return self._snapshot(strict=False)

    @_neutral_errors
    def statuses(self):
        """Strict compatibility API for callers requiring a fully valid board."""
        return self._snapshot(strict=True)[0]

    @contextmanager
    def _change(self, job):
        if _check_job(job) not in self._jobs():
            raise ReservationConflict(None)
        self._directory.mkdir(exist_ok=True)
        _check_path(self._directory, directory=True)
        base = self._base(job)
        with _locked(base.with_suffix(".lock")):
            state, visit, generation = self._state(job)
            yield base, state, visit, generation

    def _check_generation(self, state, visit, generation):
        # This comparison belongs under the same OS lock as unlink/publication.
        if self._expected is not _UNBOUND and (generation is None or self._expected != generation):
            raise ReservationConflict("submitted" if visit is not None else state)

    @_neutral_errors
    def claim(self, job):
        with self._change(job) as (base, state, visit, generation):
            if visit is not None or state == "busy":
                raise BoardError("Job unavailable")
            if state == "open":
                marker = self._marker(base, secrets.token_hex(16).encode("ascii"))
                _publish(base.with_suffix(".claim"), marker)
                generation = sha256(marker).hexdigest()
            return generation

    @_neutral_errors
    def release(self, job):
        with self._change(job) as (base, state, visit, generation):
            self._check_generation(state, visit, generation)
            if state != "mine" or visit is not None:
                raise BoardError("Cannot release this job")
            base.with_suffix(".claim").unlink()

    @_neutral_errors
    def submit(self, job, data: bytes):
        with self._change(job) as (base, state, visit, generation):
            self._check_generation(state, visit, generation)
            if state != "mine":
                raise ReservationConflict("submitted" if visit is not None else state)
            if visit is not None and data != visit:
                raise ReservationConflict("submitted")
            if self._segments is None:
                self._visit(job, data)
            else:
                transfer(data, self._segments, self._directory, job, self._source)
            if visit is None:
                _publish(base.with_suffix(".json"), data)
