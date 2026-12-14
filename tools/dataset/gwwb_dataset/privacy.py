"""Privacy assertions on every exported record and file.

The dataset carries numeric references only (track, model, skill, map and quest
numbers). Names, name references, session identifiers, paths and account-like
fields are refused. Strings must be short vocabulary tokens or SHA-256 digests.
"""
import os
import re

from . import DatasetError

FORBIDDEN_TOKENS = frozenset((
    "name", "names", "account", "accounts", "email", "mail", "login", "password", "passwd", "token", "secret",
    "path", "paths", "file", "filename", "dir", "directory", "folder", "user", "username", "player", "players",
    "character", "guild", "chat", "message", "ip", "hostname", "machine", "computer", "session", "sessions",
    "address", "phone",
))
ALLOWED_STRING = re.compile(r"[A-Za-z0-9_.+\-]{1,100}\Z")
SESSION_ID = re.compile(r"[0-9a-f]{32}\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
TEXT_PATTERNS = (re.compile(rb"[A-Za-z]:[\\/]"), re.compile(rb"\\\\"), re.compile(rb"/(home|Users|mnt)/"),
                 re.compile(rb"@[A-Za-z0-9-]+\."))
STRING_PATTERNS = tuple(re.compile(p.pattern.decode("ascii")) for p in TEXT_PATTERNS)
# Prose fields of the manifest and quality report that may contain spaces and punctuation.
PROSE_KEYS = frozenset(("decision_time", "freshness", "note", "clock_uncertainty", "uncertainty", "reason_text",
                        "inferred_rules", "description", "rule"))
PROSE = re.compile(r"[A-Za-z0-9 _.,;:=*()+\-/'<>]{1,400}\Z")
# Version identifiers such as gwwb-world/1 under these keys only.
VERSION_KEYS = frozenset(("producer", "extractor", "version"))
VERSION_STRING = re.compile(r"[a-z0-9.\-]{1,40}/[0-9.]{1,12}\Z")


def local_literals(extra=()):
    """Strings that must never appear in an export: local account and machine names, input paths."""
    values = set()
    for var in ("USERNAME", "USER", "LOGNAME", "COMPUTERNAME", "HOSTNAME", "USERDOMAIN"):
        value = os.environ.get(var)
        if value and len(value) >= 4:
            values.add(value)
    for item in extra:
        if item and len(str(item)) >= 4:
            values.add(str(item))
    return sorted(values)


def _matcher(values):
    """Case-insensitive whole-token match, so a short local name does not hit vocabulary words."""
    if not values:
        return None
    alternatives = "|".join(re.escape(v) for v in sorted(values, key=len, reverse=True))
    return re.compile(r"(?<![A-Za-z0-9])(?:" + alternatives + r")(?![A-Za-z0-9])", re.IGNORECASE)


def _tokens(key):
    return set(re.split(r"[_.\-]", key.lower()))


def check_record(record, forbidden_values=(), where="record"):
    """Raise DatasetError if a record carries a forbidden key or a non-vocabulary string."""
    literal = _matcher(forbidden_values)
    stack = [(record, None)]
    while stack:
        item, parent = stack.pop()
        if type(item) is dict:
            for key, value in item.items():
                if type(key) is not str or not ALLOWED_STRING.match(key) or _tokens(key) & FORBIDDEN_TOKENS:
                    raise DatasetError(f"Privacy check failed in {where}: forbidden key")
                stack.append((value, key))
        elif type(item) is list:
            stack.extend((value, parent) for value in item)
        elif type(item) is str:
            if SESSION_ID.match(item) or any(p.search(item) for p in STRING_PATTERNS):
                raise DatasetError(f"Privacy check failed in {where}: identifier or path pattern")
            if parent in VERSION_KEYS and VERSION_STRING.match(item):
                pass
            elif parent in PROSE_KEYS:
                if not PROSE.match(item):
                    raise DatasetError(f"Privacy check failed in {where}: unexpected text")
            elif not (ALLOWED_STRING.match(item) or DIGEST.match(item)):
                raise DatasetError(f"Privacy check failed in {where}: unexpected string")
            if literal is not None and literal.search(item):
                raise DatasetError(f"Privacy check failed in {where}: local identifier")
        elif item is None or type(item) in (bool, int, float):
            continue
        else:
            raise DatasetError(f"Privacy check failed in {where}: unexpected value type")


def check_bytes(raw, forbidden_values=(), where="file"):
    """Byte-level check for every exported file, including the human-readable timeline."""
    for pattern in TEXT_PATTERNS:
        if pattern.search(raw):
            raise DatasetError(f"Privacy check failed in {where}: path or address pattern")
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError:
        raise DatasetError(f"Privacy check failed in {where}: non-ASCII content") from None
    literal = _matcher(forbidden_values)
    if literal is not None and literal.search(text):
        raise DatasetError(f"Privacy check failed in {where}: local identifier")
    if any(ch not in "\n" and not ch.isprintable() for ch in text):
        raise DatasetError(f"Privacy check failed in {where}: control characters")
