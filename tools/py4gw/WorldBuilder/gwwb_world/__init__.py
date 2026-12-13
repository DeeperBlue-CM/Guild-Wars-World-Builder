"""Host lifecycle and local configuration for the GWWB widget."""

from collections import deque
from contextlib import ExitStack
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import secrets

from .board import _check_path, _locked, _publish, _read, _unique_keys
from .controller import Controller, SessionBusy
from .view import View
from .visit import validate_catalog


def _owner(home):
    path = home / "owner.key"
    if not path.exists():
        try:
            _publish(path, secrets.token_hex(16).encode("ascii"))
        except FileExistsError:
            pass
    if path.is_symlink() or path.stat().st_size != 32:
        raise ValueError("Invalid local reservation key")
    return path.read_text(encoding="ascii")


def _settings(home):
    path = home / "settings.json"
    if not path.exists():
        return "synthetic", None, [], [], False
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError("Invalid settings")
    config = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_keys)
    if (type(config) is not dict
            or set(config) - {"quest_ids", "dialogue_catalog", "local_names"} != {"source", "team_folder"}):
        raise ValueError("Invalid settings")
    source, folder = config["source"], config["team_folder"]
    if source not in ("synthetic", "py4gw-reforged"):
        raise ValueError("Invalid source")
    if folder is not None and (not isinstance(folder, str) or not Path(folder).is_absolute()):
        raise ValueError("Invalid team folder")
    quest_ids = config.get("quest_ids", [])
    if (type(quest_ids) is not list
            or not all(type(i) is int and 0 < i < 2**64 for i in quest_ids)
            or len(set(quest_ids)) != len(quest_ids)):
        raise ValueError("Invalid quest selection")
    catalog = config.get("dialogue_catalog", [])
    validate_catalog(catalog)
    local_names = config.get("local_names", False)
    if type(local_names) is not bool or (local_names and source != "py4gw-reforged"):
        raise ValueError("Invalid local display setting")
    return source, folder, quest_ids, catalog, local_names


def _destination_key(root):
    # Lexical only: a server may be unreachable when restoring local work.
    normalized = os.path.normcase(os.path.normpath(str(root)))
    return sha256(normalized.encode("utf-8")).hexdigest()[:20]


def _destination_folder(parent, root, key, owner):
    """Under the destination lock, remember a legacy spelling without moving pending files."""
    legacy = sha256(str(root).encode("utf-8")).hexdigest()[:20]
    exact = _check_path(parent / legacy, directory=True)
    binding = parent / (key + ".binding")

    def proof(bucket):
        context = f"v1/{parent.name}/{key}/{bucket}".encode("ascii")
        return hmac.digest(bytes.fromhex(owner), context, "sha256")

    raw = _read(binding, 52)
    if raw is not None:
        bucket = raw[:20].decode("ascii")
        if not re.fullmatch("[0-9a-f]{20}", bucket) or not hmac.compare_digest(raw[20:], proof(bucket)):
            raise ValueError("Invalid local destination binding")
        if not _check_path(parent / bucket, directory=True):
            raise ValueError("Missing local destination folder")
    else:
        bucket = legacy if exact else key
        folder = parent / bucket
        folder.mkdir(exist_ok=True)
        _check_path(folder, directory=True)
        _publish(binding, bucket.encode("ascii") + proof(bucket))
    # If two distinct pre-upgrade queues exist, each remains reachable by its
    # exact historical spelling. They share the lock but are never merged.
    return parent / (legacy if exact else bucket)


def create(home):
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    source, team, quest_ids, catalog, local_names = _settings(home)
    if source == "py4gw-reforged":
        import Py4GWCoreLib as host
        from .rich_reforged import RichReforged
        from .reforged_events import ReforgedEvents
        try:
            from Py4GWCoreLib import Dialog
        except ImportError:
            Dialog = None
        events = ReforgedEvents.from_host(getattr(host, "PyAgentEvents", None),
                                          getattr(host, "PySystem", None))
        quests = getattr(host, "Quest", None) if quest_ids else None
        provider = RichReforged(host.Map, host.AgentArray, host.Agent, Dialog, quests, quest_ids,
                                events=events, item_api=getattr(host, "PyItem", None),
                                effects=getattr(host, "Effects", None), skill=getattr(host, "Skill", None),
                                local_names=local_names)
    else:
        from .rich_source import RichSynthetic
        provider = RichSynthetic()
    if team:
        root = Path(team)
    else:
        root = home / "plans" / source
        root.mkdir(parents=True, exist_ok=True)
        if source == "synthetic" and not (root / "plan.json").exists():
            example = Path(__file__).resolve().parents[1] / "plan.example.json"
            _publish(root / "plan.json", example.read_bytes())
    owner = _owner(home)
    key = _destination_key(root)
    parent = home / "visits" / source
    parent.parent.mkdir(exist_ok=True)
    _check_path(parent.parent, directory=True)
    parent.mkdir(exist_ok=True)
    _check_path(parent, directory=True)
    with ExitStack() as guard:
        try:
            guard.enter_context(_locked(parent / (key + ".lock")))
        except OSError:
            raise SessionBusy("Destination already active or unavailable") from None
        local = _destination_folder(parent, root, key, owner)
        controller = Controller(provider, local, root, owner, shared=bool(team), catalog=catalog,
                                maps=home / "maps" / source, background=True)
        controller.session.callback(guard.pop_all().close)
    return Widget(controller)


class Widget:
    def __init__(self, controller):
        self.controller = controller
        self.view = View()
        self.actions = deque()
        self.snapshot = controller.state()

    def update(self):
        try:
            self.controller.tick()
            if self.actions:
                self.controller.command(*self.actions.popleft())
        except Exception:
            self.actions.clear()
            self.controller._notice("Action interrompue. Vérifiez le stockage et la source.", True)
        self.snapshot = self.controller.state()

    def draw(self, ui):
        # Commands are executed only from the host update loop, never during rendering.
        ui.set_next_window_size(440, 540, 4)  # ImGuiCond_FirstUseEver
        action = self.view.draw(ui, self.snapshot)
        if action and not self.actions:
            self.actions.append(action)
