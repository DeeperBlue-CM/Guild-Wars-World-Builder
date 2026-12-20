"""Which widget code is running, and whether the files on disk changed since.

The build id is a short SHA-256 over the Python files of this package, read
when the widget loads. `package_widget.py` prints the same id for a package,
so an installed copy can be matched to the package and commit it came from.
Nothing here shows a path, a user name or a time zone.
"""
from hashlib import sha256
from pathlib import Path
import time

CHECK_S = 10.0  # How often the files on disk are compared with the loaded build.


def fingerprint(items):
    """items: (name, bytes) pairs. Order does not matter. 12 hex digits."""
    digest = sha256()
    for name, data in sorted(items):
        digest.update(b"%d:%s:%d:" % (len(name), name.encode("utf-8"), len(data)))
        digest.update(data)
    return digest.hexdigest()[:12]


def _sources(folder):
    return sorted(path for path in Path(folder).glob("*.py") if path.is_file())


def read_build(folder):
    return fingerprint((path.name, path.read_bytes()) for path in _sources(folder))


def _stamp(folder):
    return tuple((path.name, info.st_size, info.st_mtime_ns)
                 for path in _sources(folder) for info in (path.stat(),))


class Build:
    """Read once at load. `changed()` rereads the folder at most every CHECK_S."""

    def __init__(self, folder=Path(__file__).resolve().parent, *, clock=time.monotonic, wall=time.localtime):
        self.folder, self.clock = Path(folder), clock
        self.id = read_build(self.folder)
        self.loaded = time.strftime("%H:%M", wall())
        self._stamp = _stamp(self.folder)
        self._checked = clock()
        self._changed = False

    def changed(self):
        """True once the Python files on disk differ from the loaded ones."""
        if self._changed or self.clock() - self._checked < CHECK_S:
            return self._changed
        self._checked = self.clock()
        try:
            stamp = _stamp(self.folder)
            if stamp != self._stamp:
                # Same bytes written again (a reinstall of this build) is not a change.
                self._stamp = stamp
                self._changed = read_build(self.folder) != self.id
        except OSError:
            pass
        return self._changed

    def state(self):
        return dict(build_id=self.id, build_loaded=self.loaded, build_changed=self.changed())
