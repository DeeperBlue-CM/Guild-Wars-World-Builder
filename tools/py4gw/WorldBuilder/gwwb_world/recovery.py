"""Private write-ahead journal. A recovered prefix always has an unverified end."""

from copy import copy
from hashlib import sha256
import json
import os
import re
import secrets

from .board import _check_path
from .visit import (MAX_BYTES, _check_context, _check_fields, _check_job,
                    _check_observation, _require, _uint, save_visit, store_object)
from .segments import manifest, read_segment, write_segment


def _json(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


def _line(previous, raw):
    digest = sha256(previous + raw).hexdigest().encode()
    return digest, b'["' + digest + b'",' + raw + b']\n'


def _validate(sample, job, source, previous):
    # Validate before writing, even for empty samples (not valid standalone visits).
    _check_fields(sample, {"t_ms", "observations", "quests", "dialogue"})
    _require(_uint(sample["t_ms"], previous))
    _require(type(sample["observations"]) is list)
    seen = set()
    dialogue = job[1] == "dialogue"
    for observation in sample["observations"]:
        _check_observation(observation, dialogue, seen)
    _check_context(sample, dialogue, source == "synthetic")


def _encoded_segment(directory, job, source, session, index, encoded, version):
    head = dict(zip(("map_id", "category", "context", "slot"), job),
                version=version, session=session, source=source, index=index, samples=[])
    raw = _json(head).replace(b'"samples":[]', b'"samples":[' + b','.join(encoded) + b']')
    _require(encoded and len(raw) <= MAX_BYTES)
    return store_object(directory, raw, ".gws").stem


class Journal:
    def __init__(self, directory, job, source, *, rich=False):
        _check_job(job, source)
        _require(not rich or job[1] in ("npc", "enemy"))
        self.encoder = None
        if rich:
            from .delta import Delta
            self.encoder = Delta(source)
        root = directory / "journal"
        root.mkdir(exist_ok=True)
        _check_path(root, directory=True)
        self.path = root / (secrets.token_hex(16) + ".jsonl")
        self.job, self.source = job, source
        self.segments = []
        self.encoded = []
        self.encoded_size = 0
        self.unsynced = None
        self.last_classic_ms = 0
        self.last_segment = None
        self.digest = b""
        # Reopening an ever-growing journal on every sample made the time per
        # append grow with the size of the file on the Windows test volume.
        self.stream = self.path.open("xb")
        self.offset = 0
        header = dict(version=1, session=self.path.stem, source=source, job=job)
        if rich:
            header.update(version=4, segments=[])
        self._write(header)

    def _write(self, record):
        return self._write_bytes(_json(record))

    def _write_bytes(self, encoded):
        stream = self.stream
        try:
            digest, raw = _line(self.digest, encoded)
            _require(stream.seek(0, os.SEEK_END) == self.offset)
            _require(stream.write(raw) == len(raw))
            stream.flush()
            os.fsync(stream.fileno())
            self.offset = stream.tell()
        except Exception:
            self.close()
            raise
        self.digest = digest
        return encoded

    def append(self, sample, previous):
        _require(self.encoder is None and self.unsynced is None)
        _validate(sample, self.job, self.source, max(previous, self.last_classic_ms))
        encoded = _json(sample)
        try:
            self._write_bytes(encoded)
        except OSError:
            # The controller can rescue this last validated sample locally.
            # Never include it in a completed visit or reread mutable values.
            self.unsynced = encoded
            self.last_classic_ms = sample["t_ms"]
            raise
        self.last_classic_ms = sample["t_ms"]
        # Cache exactly the validated, durable JSON. Never re-read mutable host
        # objects or re-encode hundreds of thousands of observations on rotation.
        self.encoded.append(encoded)

    def append_frame(self, frame, budget):
        """Validate before writing. Rotate on encoded size, not expanded state."""
        # Delta replaces its state on advance. Publish the new baseline only
        # once the bytes are durable, even when a rotation is needed.
        next_encoder = copy(self.encoder)
        delta = next_encoder.encode(frame)
        raw = _json(delta)
        result = self._append_delta(raw, budget)
        self.encoder = next_encoder
        return result

    def _append_delta(self, raw, budget):
        """Only for immutable bytes produced by a validated Delta encoder."""
        size = len(raw) + 1
        _require(size <= budget)
        rotated = bool(self.encoded and (self.encoded_size + size > budget or
                                         self.offset + size + 72 > MAX_BYTES))
        if rotated:
            self.rotate(self.encoded)
        self.encoded.append(self._write_bytes(raw))
        self.encoded_size += size
        return size, rotated

    def rotate(self, samples):
        # Until the new header is durable the old journal is still authoritative.
        # A crash can strand an object, never expose it as a finished visit.
        _require(len(self.encoded) == len(samples) and self.encoded)
        digest = _encoded_segment(self.path.parent, self.job, self.source, self.path.stem,
                                  len(self.segments), self.encoded, 4 if self.encoder else 3)
        ids = [*self.segments, digest]
        head, raw = _line(b"", _json(dict(version=4 if self.encoder else 2, session=self.path.stem, source=self.source,
                                          job=self.job, segments=ids)))
        _require(len(raw) < MAX_BYTES)
        temp = self.path.with_suffix(".next")
        with temp.open("xb") as stream:
            _require(stream.write(raw) == len(raw))
            stream.flush()
            os.fsync(stream.fileno())
        self.close()
        os.replace(temp, self.path)
        self.stream = self.path.open("ab")
        self.segments, self.digest, self.offset = ids, head, len(raw)
        self.encoded.clear()
        self.encoded_size = 0

    def finish(self, samples, elapsed, status):
        ids = self.segments.copy()
        version = 4 if self.encoder else 3
        encoded = self.encoded
        if self.unsynced is not None:
            _require(status == "partial")
            encoded = [*encoded, self.unsynced]
        if not self.encoder:
            _require(len(samples) == len(encoded) and elapsed == self.last_classic_ms)
        if encoded:
            self.last_segment = _encoded_segment(self.path.parent, self.job, self.source,
                                                 self.path.stem, len(ids), encoded, version)
            ids.append(self.last_segment)
        return manifest(self.job, self.source, self.path.stem, elapsed, ids, status, version)

    def close(self):
        self.stream.close()

    def discard(self):
        self.close()
        self.path.unlink(missing_ok=True)
        for key in self.segments + ([self.last_segment] if self.last_segment else []):
            (self.path.parent / (key + ".gws")).unlink(missing_ok=True)

    def preserve_context(self):
        self.close()
        self.path.rename(self.path.with_suffix(".context"))


def _prefix(path, source, destination):
    samples, job, digest, elapsed, size = [], None, b"", 0, 0
    ids, observed, context, broken = [], False, False, False
    decoder = None
    with path.open("rb") as stream:
        while True:
            raw = stream.readline(MAX_BYTES + 1)
            if not raw:
                # Even a complete sequence of empty samples may be the prefix
                # of a truncated visit. Keep it for inspection, never publish it.
                broken = job is None or not (observed or context)
                break
            try:
                _require(len(raw) <= MAX_BYTES and raw.endswith(b"\n"))
                _, record = json.loads(raw)
                digest, expected = _line(digest, _json(record))
                _require(raw == expected)
                if job is None:
                    _require(type(record) is dict and type(record.get("version")) is int
                             and record["version"] in (1, 2, 4))
                    fields = {"version", "session", "source", "job"}
                    _check_fields(record, fields | ({"segments"} if record["version"] != 1 else set()))
                    _require(record["source"] == source and record["session"] == path.stem
                             and re.fullmatch("[0-9a-f]{32}", path.stem)
                             and type(record["job"]) is list)
                    job = tuple(record["job"])
                    _check_job(job, source)
                    if record["version"] == 4:
                        from .delta import Delta
                        _require(job[1] in ("npc", "enemy"))
                        decoder = Delta(source)
                    if record["version"] != 1:
                        chain = record["segments"]
                        _require(type(chain) is list and (chain or decoder))
                        for index, key in enumerate(chain):
                            blob, rows, elapsed = read_segment(path.parent, key, job, source,
                                                               path.stem, index, elapsed, decoder)
                            # Do not consume the journal if the output disk fails.
                            try:
                                store_object(destination, blob, ".gws")
                            except ValueError:
                                raise OSError("Partial storage unavailable") from None
                            ids.append(key)
                            if decoder:
                                observed |= bool(decoder.highest)
                                context |= any(s.get("quests") or s.get("interactions") for s in rows)
                            else:
                                observed |= any(s["observations"] for s in rows)
                                context |= any(s["quests"] or s["dialogue"] for s in rows)
                            del blob, rows
                else:
                    size += len(_json(record)) + 1
                    _require(size + 512 <= MAX_BYTES)
                    if decoder:
                        frame = decoder.decode(record)
                        observed |= bool(frame["entities"])
                        context |= bool(frame["quests"] or frame["interactions"])
                    else:
                        _validate(record, job, source, elapsed)
                        observed |= bool(record["observations"])
                        context |= bool(record["quests"] or record["dialogue"])
                    elapsed = record["t_ms"]
                    samples.append(record)
            except (TypeError, ValueError, RecursionError, OverflowError):
                # Never splice samples across a missing, invalid or torn line.
                broken = True
                break
    if observed:
        if samples:
            if decoder:
                ids.append(_encoded_segment(destination, job, source, path.stem, len(ids),
                                            [_json(row) for row in samples], 4))
            else:
                ids.append(write_segment(destination, job, source, path.stem, len(ids), samples))
        payload = manifest(job, source, path.stem, elapsed, ids, "partial", 4 if decoder else 3)
        save_visit(destination, payload, segmented=True)
    return observed, context, broken, ids


def recover(directory, source):
    """Run only under the local session lock. Leave evidence intact on I/O errors."""
    root = directory / "journal"
    if not _check_path(root, directory=True):
        return 0, 0
    recovered = damaged = 0
    for path in sorted(root.glob("*.jsonl")):
        if not _check_path(path):
            continue
        observed, context, broken, ids = _prefix(path, source, directory / "partial")
        if observed:
            recovered += 1
        if broken:
            # Keep the original including the untrusted tail outside the replay queue.
            path.rename(path.with_suffix("." + secrets.token_hex(8) + ".damaged"))
            damaged += 1
        elif context and not observed:
            path.rename(path.with_suffix(".context"))
        else:
            path.unlink()
            for key in ids:
                (root / (key + ".gws")).unlink(missing_ok=True)
    return recovered, damaged
