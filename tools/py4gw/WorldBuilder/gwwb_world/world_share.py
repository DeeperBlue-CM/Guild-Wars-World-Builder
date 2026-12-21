"""Copy sealed recordings to a synced folder the tester chose (ADR 0006).

Off until the tester checks a folder and agrees. Only recordings sealed after
the agreement are copied, with their decor snapshots and span clocks, under
<folder>/gwwb-share-v1/<contributor>/. Nothing else from the GWWB data folder
is ever copied. Copies run on one background thread and never block a
recording. The tester's sync client, not GWWB, moves the files further.
"""
import calendar
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import time

from . import world_clock, world_progress, world_props
from .world_store import MAX_BYTES

# Raised when a shared recording holds more than the tester agreed to. 2: quest log and
# story progress (ADR 0007). An older agreement stops sharing until the tester agrees again.
CONSENT_VERSION = 2
LAYOUT = "gwwb-share-v1"
SOURCE = "py4gw-reforged"
SETTINGS = "share.json"
LEDGER = "share-sent.json"
RETRY_S = 300.0
MAX_TEXT = 255  # The host input field holds 255 bytes.
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_HEX32 = re.compile(r"^[0-9a-f]{32}$")
_CONTRIBUTOR = re.compile(r"^[0-9a-f]{16}$")

MESSAGES = {
    "missing": "Folder not found. Paste the full path of the synced folder the owner shared with you.",
    "inside": "Choose a folder outside the GWWB data folder.",
    "unwritable": "GWWB cannot write to that folder. Check that it is synced and shared with you.",
    "checked": "Folder checked. Read what is shared below, then agree to start.",
    "agreed": "Sharing is on. New recordings are copied after each save.",
    "paused": "Sharing paused. Nothing already shared was changed.",
    "resumed": "Sharing resumed.",
    "unreachable": "The shared folder is not reachable. Recordings wait and are sent later.",
    "settings": "The sharing settings could not be saved. Sharing stays off.",
    "withdrawn": "Removed {n} shared files from the folder. Copies the owner already collected stay with "
                 "the owner: ask them to delete those.",
    "withdraw_failed": "Some shared files could not be removed. Check the folder, then try again.",
    "renewed": "Thank you. New recordings will be shared, with their quest log.",
}


def _write_json(path, value):
    """Replace a small local JSON file. A crash leaves the old file or none."""
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    tmp = path.with_name(path.name + f".{secrets.token_hex(4)}.part")
    with tmp.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


def _read_json(path, limit=4 * 1024 * 1024):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
            return None
        return json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return None


def _valid_settings(value):
    if type(value) is not dict or value.get("layout") != LAYOUT:
        return None
    folder, contributor = value.get("folder"), value.get("contributor")
    before = value.get("before")
    if (type(folder) is not str or not folder or type(contributor) is not str or not _CONTRIBUTOR.match(contributor)
            or type(value.get("enabled")) is not bool or type(value.get("consent")) is not int
            or type(value.get("since")) not in (int, float) or type(before) is not list
            or not all(type(x) is str and _HEX64.match(x) for x in before)):
        return None
    return value


def _inside(child, parent):
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def check_folder(text, home):
    """Return (code, Path or None). Writes and removes one probe file."""
    text = (text or "").strip().strip('"').strip()
    if not text or len(text.encode("utf-8")) > MAX_TEXT:
        return "missing", None
    path = Path(text)
    try:
        if not path.is_absolute() or path.is_symlink() or not path.is_dir():
            return "missing", None
        folder, data = path.resolve(), Path(home).resolve()
    except (OSError, ValueError):
        return "missing", None
    if _inside(folder, data) or _inside(data, folder):
        return "inside", None
    probe = folder / f".gwwb-probe-{secrets.token_hex(6)}.tmp"
    try:
        with probe.open("xb") as stream:
            stream.write(b"GWWB folder check. Safe to delete.\n")
            stream.flush()
            os.fsync(stream.fileno())
        probe.unlink()
    except OSError:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass
        return "unwritable", None
    return "checked", folder


def _copy(source, target):
    """Copy one sealed file, then read it back. Raises OSError on any mismatch."""
    data = source.read_bytes()
    if target.is_symlink():
        raise OSError("Unexpected link")
    if target.is_file() and target.read_bytes() == data:
        return
    tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.part")
    try:
        with tmp.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, target)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    if target.read_bytes() != data:
        raise OSError("Copy check failed")


def _index_side_files(root, known):
    """Session id of each decor, clock and progress file not seen yet. Unreadable files are skipped."""
    found = {}
    for folder, lister, loader in (("maps", world_props.list_snapshots, world_props.load),
                                   ("clock", world_clock.list_records, world_clock.load),
                                   ("progress", world_progress.list_records, world_progress.load)):
        try:
            paths = lister(root)
        except (OSError, ValueError):
            continue
        for path in paths:
            key = f"{folder}/{path.name}"
            if key in known:
                continue
            try:
                body = loader(path)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            session = body.get("session")
            if type(session) is str and _HEX32.match(session):
                found[key] = dict(session=session, utc=body.get("utc") if folder == "clock" else None)
    return found


def _utc_minute(text):
    try:
        return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%MZ"))
    except (TypeError, ValueError, OverflowError):
        return None


def sync(root, settings, sent, index):
    """Copy every recording sealed after the agreement and not sent yet.

    Pure with respect to the caller's state: returns (sent additions, index
    additions, waiting count, error code or None).
    """
    root = Path(root)
    index_add = _index_side_files(root, index)
    side = {**index, **index_add}
    by_session = {}
    for key, item in side.items():
        by_session.setdefault(item["session"], []).append(key)
    dest = Path(settings["folder"]) / LAYOUT / settings["contributor"]
    skip = set(settings["before"]) | set(sent)
    added, waiting, error = {}, 0, None
    since = settings["since"]
    for status in ("saved", "partial"):
        folder = root / status
        if folder.is_symlink() or not folder.is_dir():
            continue
        for manifest in sorted(folder.glob("*.json")):
            sha = manifest.stem
            if not _HEX64.match(sha) or sha in skip:
                continue
            try:
                if manifest.is_symlink() or manifest.stat().st_mtime < since:
                    continue
                data = manifest.read_bytes()
                if len(data) > MAX_BYTES or sha256(data).hexdigest() != sha:
                    continue
                record = json.loads(data)
                if record.get("source") != SOURCE or record.get("status") not in ("complete", "partial"):
                    continue
                session = record["session"]
                segments = record["segments"]
                if not (type(session) is str and _HEX32.match(session) and type(segments) is list
                        and all(type(s) is str and _HEX64.match(s) for s in segments)):
                    continue
            except (OSError, ValueError, KeyError, TypeError):
                continue
            starts = [_utc_minute(side[key]["utc"]) for key in by_session.get(session, ())
                      if key.startswith("clock/")]
            if any(start is not None and start < since - 60 for start in starts):
                continue  # Started before the agreement, sealed after it: never shared.
            files = [(manifest, f"sessions/{manifest.name}")]
            files += [(folder / f"{s}.gws", f"sessions/{s}.gws") for s in segments]
            files += [(root / key, key) for key in sorted(by_session.get(session, ()))]
            try:
                for sub in ("sessions", "maps", "clock", "progress"):
                    (dest / sub).mkdir(parents=True, exist_ok=True)
                for source, relative in files:
                    _copy(source, dest / relative)
            except OSError:
                waiting += 1
                error = "unreachable"
                continue
            added[sha] = [relative for _, relative in files]
    return added, index_add, waiting, error


def withdraw(settings, sent):
    """Delete only the files this computer recorded as sent. Returns (removed, failed)."""
    dest = Path(settings["folder"]) / LAYOUT / settings["contributor"]
    removed = failed = 0
    for relatives in sent.values():
        for relative in relatives:
            target = dest / relative
            try:
                if target.is_symlink():
                    failed += 1
                    continue
                if target.is_file():
                    target.unlink()
                    removed += 1
            except OSError:
                failed += 1
    for sub in ("sessions", "maps", "clock", "progress", ""):
        try:
            (dest / sub).rmdir()  # Only when empty.
        except OSError:
            pass
    return removed, failed


class Share:
    """Tester side of ADR 0006. All disk copies happen on one worker thread."""

    def __init__(self, home, *, clock=time.monotonic, wall=time.time):
        self.home = Path(home)
        self.root = self.home / "sessions" / SOURCE
        self.clock, self.wall = clock, wall
        self.settings = _valid_settings(_read_json(self.home / SETTINGS))
        ledger = _read_json(self.home / LEDGER) or {}
        sent, index = ledger.get("sent"), ledger.get("index")
        self.sent = sent if type(sent) is dict else {}
        self.index = index if type(index) is dict else {}
        self.candidate = None
        self.message = ""
        self.error = None
        self.waiting = 0
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="GWWB-share")
        self.job = None
        self.job_kind = None
        self.next_sync = 0.0
        self.closed = False

    # Tester choices -----------------------------------------------------------

    def check(self, text):
        code, folder = check_folder(text, self.home)
        self.candidate = folder
        self.message = MESSAGES[code]

    def cancel(self):
        self.candidate, self.message = None, ""

    def agree(self):
        if self.candidate is None:
            return
        before = self._manifests()
        contributor = self.settings["contributor"] if self.settings else secrets.token_hex(8)
        previous = list(self.settings["before"]) if self.settings else []
        value = dict(layout=LAYOUT, folder=str(self.candidate), contributor=contributor,
                     consent=CONSENT_VERSION, since=self.wall(), enabled=True,
                     before=sorted(set(before) | set(previous)))
        if self._save_settings(value):
            self.candidate = None
            self.message = MESSAGES["agreed"]
            self.kick()

    def _manifests(self, newer_than=None):
        found = []
        for status in ("saved", "partial"):
            folder = self.root / status
            if folder.is_symlink() or not folder.is_dir():
                continue
            for path in folder.glob("*.json"):
                try:
                    if _HEX64.match(path.stem) and (newer_than is None or path.stat().st_mtime >= newer_than):
                        found.append(path.stem)
                except OSError:
                    continue
        return found

    def _outdated(self):
        return self.settings is not None and self.settings["consent"] < CONSENT_VERSION

    def renew(self):
        """Agree to the current list. Recordings saved before now stay private."""
        if not self._outdated():
            return
        before = set(self._manifests()) - set(self.sent)
        value = {**self.settings, "consent": CONSENT_VERSION, "since": self.wall(), "enabled": True,
                 "before": sorted(set(self.settings["before"]) | before)}
        value.pop("paused", None)
        if self._save_settings(value):
            self.message = MESSAGES["renewed"]
            self.kick()

    def pause(self):
        if self.settings and self.settings["enabled"]:
            if self._save_settings({**self.settings, "enabled": False, "paused": self.wall()}):
                self.message = MESSAGES["paused"]

    def resume(self):
        """Recordings saved while paused stay private."""
        settings = self.settings
        if settings and not settings["enabled"]:
            paused = settings.get("paused")
            during = self._manifests(paused) if type(paused) in (int, float) else []
            value = {**settings, "enabled": True,
                     "before": sorted(set(settings["before"]) | set(during) - set(self.sent))}
            value.pop("paused", None)
            if self._save_settings(value):
                self.message = MESSAGES["resumed"]
                self.kick()

    def withdraw(self):
        if self.settings is None or self.job is not None:
            return
        self.job_kind = "withdraw"
        self.job = self.pool.submit(withdraw, dict(self.settings), {k: list(v) for k, v in self.sent.items()})

    # Background copies --------------------------------------------------------

    def kick(self):
        """Copy as soon as possible, for example right after a save."""
        self.next_sync = 0.0

    def tick(self):
        if self.closed:
            return
        if self.job is not None:
            if not self.job.done():
                return
            self._finish()
        if (self.settings and self.settings["enabled"] and not self._outdated()
                and self.clock() >= self.next_sync):
            self.job_kind = "sync"
            self.job = self.pool.submit(sync, self.root, dict(self.settings), dict(self.sent), dict(self.index))
            self.next_sync = self.clock() + RETRY_S

    def _finish(self):
        job, kind = self.job, self.job_kind
        self.job = self.job_kind = None
        try:
            result = job.result()
        except Exception:
            self.error = "unreachable"
            return
        if kind == "sync":
            added, index_add, waiting, error = result
            self.sent.update(added)
            self.index.update(index_add)
            self.waiting, self.error = waiting, error
            if added or index_add:
                self._save_ledger()
        else:
            removed, failed = result
            withdrawn = set(self.sent)
            self.sent = {}
            self._save_ledger()
            self._save_settings({**self.settings, "enabled": False,
                                 "before": sorted(set(self.settings["before"]) | withdrawn)})
            self.message = (MESSAGES["withdraw_failed"] if failed else
                            MESSAGES["withdrawn"].format(n=removed))

    # Local files --------------------------------------------------------------

    def _save_settings(self, value):
        try:
            _write_json(self.home / SETTINGS, value)
        except OSError:
            self.message = MESSAGES["settings"]
            return False
        self.settings = value
        return True

    def _save_ledger(self):
        try:
            _write_json(self.home / LEDGER, dict(sent=self.sent, index=self.index))
        except OSError:
            self.error = "unreachable"

    def state(self):
        settings = self.settings
        if self.candidate is not None:
            mode = "checked"
        elif settings is None:
            mode = "off"
        elif self._outdated():
            mode = "renew"
        else:
            mode = "on" if settings["enabled"] else "paused"
        return dict(share_mode=mode, share_sent=len(self.sent), share_waiting=self.waiting,
                    share_error=MESSAGES.get(self.error, "") if mode == "on" else "",
                    share_message=self.message, share_busy=self.job is not None,
                    share_files=sum(len(v) for v in self.sent.values()))

    def close(self):
        self.closed = True
        self.pool.shutdown(wait=False, cancel_futures=True)
