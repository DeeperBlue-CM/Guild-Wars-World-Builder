"""gwwb-session v1 storage: journal, segments, manifest, reader and recovery.

Only validated canonical rows are written. Session length is not bounded by
the 16 MiB object limit: segments rotate and the manifest lists them in order.
The seal detects accidental edits only. It never authenticates the producer.
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets

from .board import _check_path, _read
from .profiles import require, uint
from .visit import MAX_BYTES, store_object
from .world_delta import SessionCodec
from .world_schema import FORMAT, PRODUCER, SOURCES, VERSION

HEADROOM = 512          # Segment envelope.
LINE_OVERHEAD = 72      # Digest prefix and brackets of a journal line.


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _hex(value, size):
    return type(value) is str and len(value) == size and re.fullmatch("[0-9a-f]+", value) is not None


def _line(previous, raw):
    digest = sha256(previous + raw).hexdigest().encode()
    return digest, b'["' + digest + b'",' + raw + b']\n'


def _segment_bytes(source, session, index, rows):
    head = dict(format=FORMAT, index=index, rows=[], session=session, source=source, version=VERSION)
    raw = canonical(head).replace(b'"rows":[]', b'"rows":[' + b",".join(rows) + b"]", 1)
    require(rows and len(raw) <= MAX_BYTES)
    return raw


def manifest(source, session, duration, segments, status, summary):
    require(source in SOURCES and _hex(session, 32) and uint(duration))
    require(status in ("complete", "partial"))
    require(type(segments) is list and segments and all(_hex(h, 64) for h in segments))
    require(len(set(segments)) == len(segments))
    record = dict(format=FORMAT, version=VERSION, producer=PRODUCER, source=source, session=session,
                  status=status, duration_ms=duration, segments=segments, summary=summary)
    data = canonical(dict(record, seal=sha256(canonical(record)).hexdigest()))
    require(len(data) <= MAX_BYTES)
    return data


class SessionJournal:
    """Write-ahead log of one session. Owned by a single writer thread at a time."""

    def __init__(self, root, source):
        require(source in SOURCES)
        self.root = Path(root)
        self.directory = self.root / "journal"
        self.directory.mkdir(parents=True, exist_ok=True)
        require(_check_path(self.directory, directory=True))
        self.source = source
        self.session = secrets.token_hex(16)
        self.path = self.directory / (self.session + ".jsonl")
        self.segments = []
        self.pending = []           # Durable rows not yet in a segment.
        self.pending_size = 0
        self.digest = b""
        self.final_segment = None
        self.stream = self.path.open("xb")
        self.offset = 0
        self._write([self._header()])

    def _header(self):
        return canonical(dict(format=FORMAT, version=VERSION, session=self.session,
                              source=self.source, segments=self.segments))

    def _write(self, encoded, sync=True):
        stream = self.stream
        digest = self.digest
        try:
            chunks = []
            for raw in encoded:
                digest, line = _line(digest, raw)
                chunks.append(line)
            blob = b"".join(chunks)
            require(stream.seek(0, os.SEEK_END) == self.offset)
            require(stream.write(blob) == len(blob))
            stream.flush()
            if sync:
                os.fsync(stream.fileno())
            self.offset = stream.tell()
        except Exception:
            self.close()
            raise
        self.digest = digest

    def append(self, rows, sync=True):
        """Group commit of already validated canonical rows. Returns rotations."""
        rotations = 0
        batch = []
        for raw in rows:
            size = len(raw) + 1
            require(size + HEADROOM <= MAX_BYTES)
            if self.pending and (self.pending_size + sum(len(r) + 1 for r in batch) + size + HEADROOM > MAX_BYTES
                                 or self.offset + sum(len(r) + LINE_OVERHEAD for r in batch)
                                 + size + LINE_OVERHEAD > MAX_BYTES):
                if batch:
                    self._commit(batch, sync)
                    batch = []
                self.rotate()
                rotations += 1
            batch.append(raw)
        if batch:
            self._commit(batch, sync)
        return rotations

    def _commit(self, batch, sync):
        self._write(batch, sync)
        self.pending.extend(batch)
        self.pending_size += sum(len(r) + 1 for r in batch)

    def rotate(self):
        # Until the new header is durable the old journal stays authoritative.
        require(self.pending)
        raw = _segment_bytes(self.source, self.session, len(self.segments), self.pending)
        digest = store_object(self.directory, raw, ".gws").stem
        segments = [*self.segments, digest]
        head, line = _line(b"", canonical(dict(format=FORMAT, version=VERSION, session=self.session,
                                               source=self.source, segments=segments)))
        temp = self.path.with_suffix(".next")
        with temp.open("xb") as stream:
            require(stream.write(line) == len(line))
            stream.flush()
            os.fsync(stream.fileno())
        self.close()
        os.replace(temp, self.path)
        self.stream = self.path.open("ab")
        self.segments, self.digest, self.offset = segments, head, len(line)
        self.pending, self.pending_size = [], 0

    def finish(self, status, duration, summary):
        """Write the last segment and return the manifest bytes. Rows stay in the journal."""
        ids = self.segments.copy()
        if self.pending:
            raw = _segment_bytes(self.source, self.session, len(ids), self.pending)
            self.final_segment = store_object(self.directory, raw, ".gws").stem
            ids.append(self.final_segment)
        return manifest(self.source, self.session, duration, ids, status, summary)

    def publish(self, data, status):
        """Move a verified session out of the journal. The journal is removed last."""
        target = self.root / ("saved" if status == "complete" else "partial")
        record = json.loads(data)
        for digest in record["segments"]:
            raw = _read(self.directory / (digest + ".gws"), MAX_BYTES)
            require(raw is not None and sha256(raw).hexdigest() == digest)
            store_object(target, raw, ".gws")
        read_session(data, target, allow_partial=status == "partial")
        path = store_object(target, data, ".json")
        self.discard()
        return path

    def close(self):
        if not self.stream.closed:
            self.stream.close()

    def discard(self):
        self.close()
        self.path.unlink(missing_ok=True)
        for digest in {*self.segments, *([self.final_segment] if self.final_segment else [])}:
            (self.directory / (digest + ".gws")).unlink(missing_ok=True)


def read_segment(directory, digest, source, session, index, codec, on_row=None):
    require(_hex(digest, 64))
    raw = _read(Path(directory) / (digest + ".gws"), MAX_BYTES)
    require(raw is not None and sha256(raw).hexdigest() == digest)
    record = json.loads(raw.decode("utf-8"))
    require(type(record) is dict and set(record) == {"format", "index", "rows", "session", "source", "version"})
    require(record["format"] == FORMAT and record["version"] == VERSION and record["source"] == source
            and record["session"] == session and record["index"] == index)
    rows = record["rows"]
    require(type(rows) is list and rows)
    require(raw == _segment_bytes(source, session, index, [canonical(r) for r in rows]))
    for row in rows:
        decoded = codec.decode(row)
        if on_row:
            on_row(decoded)
    return raw


def read_session(data, directory, *, allow_partial=False, on_row=None, on_segment=None):
    """Validate a manifest and all of its segments in order. Returns the manifest record.

    on_row receives span and break rows unchanged and decoded frames for frame rows.
    """
    try:
        require(type(data) is bytes and 0 < len(data) <= MAX_BYTES)
        record = json.loads(data.decode("utf-8"))
        require(type(record) is dict and set(record) == {"format", "version", "producer", "source", "session",
                                                         "status", "duration_ms", "segments", "summary", "seal"})
        require(record["format"] == FORMAT and record["version"] == VERSION and record["producer"] == PRODUCER)
        require(record["status"] == "complete" or (allow_partial and record["status"] == "partial"))
        require(manifest(record["source"], record["session"], record["duration_ms"], record["segments"],
                         record["status"], record["summary"]) == data)
        codec = SessionCodec()
        for index, digest in enumerate(record["segments"]):
            raw = read_segment(directory, digest, record["source"], record["session"], index, codec, on_row)
            if on_segment:
                on_segment(digest + ".gws", raw)
        require(codec.frames > 0 and codec.last_t == record["duration_ms"])
        require(canonical(codec.summary()) == canonical(record["summary"]))
        if record["status"] == "complete":
            require(codec.span is None)
        return record
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, OverflowError):
        raise ValueError("Invalid world session") from None


def load_session(path, *, allow_partial=False):
    """Read a manifest file and return (record, rows) with decoded frames."""
    path = Path(path)
    data = _read(path, MAX_BYTES)
    require(data is not None and path.suffix == ".json" and path.stem == sha256(data).hexdigest())
    rows = []
    record = read_session(data, path.parent, allow_partial=allow_partial, on_row=rows.append)
    return record, rows


def _recover_one(path, source, destination):
    """Return (frames, broken). Writes a partial session for any verified frame."""
    codec, digest, segments, rows, broken = SessionCodec(), b"", [], [], False
    header = None
    with path.open("rb") as stream:
        while True:
            line = stream.readline(MAX_BYTES + 1)
            if not line:
                break
            try:
                require(len(line) <= MAX_BYTES and line.endswith(b"\n"))
                _, value = json.loads(line)
                raw = canonical(value)
                digest, expected = _line(digest, raw)
                require(line == expected)
                if header is None:
                    require(type(value) is dict and set(value) == {"format", "version", "session", "source",
                                                                   "segments"})
                    require(value["format"] == FORMAT and value["version"] == VERSION
                            and value["source"] == source and value["session"] == path.stem)
                    header = value
                    for index, key in enumerate(value["segments"]):
                        blob = read_segment(path.parent, key, source, path.stem, index, codec)
                        store_object(destination, blob, ".gws")
                        segments.append(key)
                else:
                    codec.decode(value)
                    rows.append(raw)
            except (ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError, OSError):
                broken = True
                break
    if header is None:
        return 0, True
    if codec.frames:
        if rows:
            raw = _segment_bytes(source, path.stem, len(segments), rows)
            segments.append(store_object(destination, raw, ".gws").stem)
        data = manifest(source, path.stem, codec.last_t, segments, "partial", codec.summary())
        read_session(data, destination, allow_partial=True)
        store_object(destination, data, ".json")
    return codec.frames, broken


def recover(root, source):
    """Run under the recorder lock. Never deletes unverified evidence."""
    directory = Path(root) / "journal"
    if not _check_path(directory, directory=True):
        return 0, 0
    recovered = damaged = 0
    for path in sorted(directory.glob("*.jsonl")):
        if not (_check_path(path) and _hex(path.stem, 32)):
            continue
        try:
            frames, broken = _recover_one(path, source, Path(root) / "partial")
        except (OSError, ValueError):
            # Output disk failure: keep the journal for a later attempt.
            damaged += 1
            continue
        recovered += bool(frames)
        header = None
        try:
            with path.open("rb") as stream:
                first = stream.readline(MAX_BYTES + 1)
            header = json.loads(first)[1]
        except (OSError, ValueError, IndexError, TypeError):
            pass
        if broken:
            path.rename(path.with_suffix("." + secrets.token_hex(8) + ".damaged"))
            damaged += 1
            continue
        path.unlink()
        for key in (header or {}).get("segments", []) if type(header) is dict else []:
            if _hex(key, 64):
                (directory / (key + ".gws")).unlink(missing_ok=True)
    return recovered, damaged


def list_sessions(root):
    """Saved and partial manifests, newest first, without reading segments."""
    result = []
    for status in ("saved", "partial"):
        folder = Path(root) / status
        if not _check_path(folder, directory=True):
            continue
        for path in folder.glob("*.json"):
            try:
                data = _read(path, MAX_BYTES)
                record = json.loads(data)
                summary = record["summary"]
                result.append(dict(path=path, status=record["status"], duration_ms=record["duration_ms"],
                                   frames=summary["frames"], tracks=summary["tracks"], events=summary["events"],
                                   maps=sorted({s["map_id"] for s in summary["spans"] if s["map_id"]}),
                                   modified=path.stat().st_mtime))
            except (OSError, ValueError, KeyError, TypeError):
                continue
    result.sort(key=lambda item: item["modified"], reverse=True)
    return result
