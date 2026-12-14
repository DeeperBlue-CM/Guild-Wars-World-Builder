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

from .board import _check_path, _locked, _plan, _publish, _read, _unique_keys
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
    raw = _read(home / "settings.json", 1024 * 1024)
    if raw is None:
        return "synthetic", None, [], [], False
    config = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_keys)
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


def _status(home, code):
    """Local bootstrap state only. No path, host data, identifiers or exception text."""
    try:
        import tempfile
        f = tempfile.NamedTemporaryFile(dir=home, delete=False, suffix=".part")
        try:
            with f:
                f.write(json.dumps({"version": 1, "state": code}).encode("ascii"))
            Path(f.name).replace(home / "widget-status.json")
        finally:
            Path(f.name).unlink(missing_ok=True)
    except OSError:
        pass


def _pilot_plan(home):
    """Local pilot only, after the explicit switch. Never replace a board."""
    root = home / "plans" / "py4gw-reforged"
    for folder in (root.parent, root):
        if not _check_path(folder, directory=True):
            folder.mkdir(exist_ok=True)
            if not _check_path(folder, directory=True):
                raise OSError("Local directory unavailable")
    path = root / "plan.json"
    added = False
    if not _check_path(path):
        # A missing plan in a previously used board requires recovery, not a reset.
        if any(root.iterdir()):
            raise ValueError("Incomplete board")
        jobs = [dict(map_id=m, category=c, context=n, slot=1)
                for m in (280, 430) for n in (1, 2) for c in ("npc", "enemy")]
        try:
            _publish(path, json.dumps(dict(version=1, jobs=jobs), indent=2).encode())
            added = True
        except FileExistsError:
            pass  # Another writer won. Validate their file instead.
    if not _plan(path):
        raise ValueError("No jobs")
    return added


_STAGES = {
    "settings": "Réglages locaux illisibles.",
    "plan": "Plan local incomplet ou illisible.",
    "host": "Chargement de Py4GW impossible.",
    "provider": "Interface Reforged indisponible.",
    "storage": "Dossier de stockage indisponible.",
    "session": "Ouverture du journal impossible.",
    "session_busy": "Le carnet est déjà ouvert ou verrouillé.",
    "wrong_provider": "Source inattendue.",
}


def create_app(home):
    """World Recorder entry point. The legacy notebook opens on demand only."""
    from .world_app import WorldApp
    home = Path(home)
    try:
        app = WorldApp(home, legacy_factory=create)
    except Exception as exc:
        _status(home, "world_" + type(exc).__name__.lower()[:24])
        raise
    _status(home, "world_" + ("unavailable" if app.recorder is None else
                              "live" if app.recorder.source.source == "py4gw-reforged" else "simulation"))
    return app


def create(home, *, real_local=False, _progress=None):
    home = Path(home)
    progress = {} if _progress is None else _progress
    progress["stage"] = "settings"
    try:
        return _open_widget(home, real_local, progress)
    except Exception as exc:
        if isinstance(exc, SessionBusy):
            progress["stage"] = "session_busy"
        # Only fixed codes leave this handler. Never persist an exception message.
        kind = next((name for cls, name in (
            (FileNotFoundError, "missing"), (PermissionError, "access"),
            (OSError, "io"), (ImportError, "import"), (AttributeError, "api"),
            (ValueError, "invalid"), (TypeError, "type"), (RuntimeError, "runtime"))
            if isinstance(exc, cls)), "other")
        _status(home, progress["stage"] + "_" + kind)
        raise


def _open_widget(home, real_local, progress):
    home.mkdir(parents=True, exist_ok=True)
    source, team, quest_ids, catalog, local_names = _settings(home)
    added = False
    if real_local:
        # No share, no synthetic jobs, no implicit collection.
        if team is not None:
            raise ValueError("Shared profile")
        if source != "py4gw-reforged":
            source, quest_ids, catalog, local_names = "py4gw-reforged", [], [], False
        progress["stage"] = "plan"
        added = _pilot_plan(home)
    if source == "py4gw-reforged":
        progress["stage"] = "host"
        import Py4GWCoreLib as host
        from . import rich_reforged
        # Py4GW re-executes the package on enable but caches its child modules.
        # Refresh only the old provider before constructing a new session.
        if __name__ == "_gwwb_world" and not hasattr(rich_reforged, "EXTRA_NPC_GROUPS"):
            from importlib import reload
            reload(rich_reforged)
        RichReforged = rich_reforged.RichReforged
        from .reforged_events import ReforgedEvents
        try:
            from Py4GWCoreLib import Dialog
        except ImportError:
            Dialog = None
        progress["stage"] = "provider"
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
    progress["stage"] = "storage"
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
        progress["stage"] = "session"
        controller = Controller(provider, local, root, owner, shared=bool(team), catalog=catalog,
                                maps=home / "maps" / source, background=True)
        controller.session.callback(guard.pop_all().close)
    if controller.source != source:
        controller.close()
        progress["stage"] = "wrong_provider"
        raise ValueError("Unexpected provider")
    _status(home, "real_pilot" if added else "real_manual" if real_local else source)
    return Widget(controller, home)


class RecorderView(View):
    def _board(self, ui, state, width):
        if not state["shared"]:
            if state["source"] == "synthetic":
                ui.text_wrapped("Démonstration · Les données sont fictives.")
                ui.text_wrapped("Si le plan manque, le bouton prépare les cartes 280 et 430 en local.")
                if not state["working"] and ui.button("Ouvrir mon plan réel##real-local"):
                    return "real", None
            else:
                jobs = state["jobs"]
                here = state["current_map"]
                if state["working"]:
                    ui.text_wrapped("Vérification du plan en cours…")
                elif here and jobs:
                    places = sorted({job[0] for job in jobs})
                    if here not in places:
                        ui.text_wrapped("Cartes du plan à rejoindre · "
                                        + ", ".join(str(m) for m in places[:10]))
                    else:
                        offered = False
                        for category, label in (("npc", "les PNJ"), ("enemy", "les ennemis")):
                            candidates = [job for job, status in jobs.items()
                                          if job[:2] == (here, category) and status in ("mine", "open")]
                            if candidates:
                                offered = True
                                job = min(candidates, key=lambda j: (jobs[j] != "mine", j))
                                if ui.button(f"Enregistrer {label} · contexte {job[2]}##record-{category}"):
                                    return "record", job
                        if offered:
                            ui.text_wrapped("Le bouton réserve la visite et démarre ici. Termine avant de changer de carte.")
                        else:
                            ui.text_wrapped("Aucune visite disponible sur cette carte. Vérifie les dépôts et les réservations.")
            ui.separator()
        return super()._board(ui, state, width)


class Widget:
    def __init__(self, controller, home=None):
        self.controller = controller
        self.home = home
        self.view = RecorderView()
        self.actions = deque()
        self.snapshot = controller.state()
        self.start_after_claim = None

    def _switch(self):
        old = self.controller
        if old.source != "synthetic" or old.shared or old.active or old.pending or old.request:
            return
        progress = {}
        try:
            app = create(self.home, real_local=True, _progress=progress)
        except Exception:
            old._notice("Mode réel indisponible. " + _STAGES[progress["stage"]], True)
            return
        try:
            old.close()
        except Exception:
            app.controller.close()
            raise
        self.controller, self.view = app.controller, app.view
        self.actions.clear()

    def _record(self, job):
        c = self.controller
        if (c.source != "py4gw-reforged" or c.shared or c.request or c.active or c.pending
                or not job or job[0] != c.current_map or job[1] not in ("npc", "enemy")):
            return
        if c.jobs.get(job) == "mine":
            c.command("start", job)
        elif c.jobs.get(job) == "open":
            c.command("claim", job)
            if c.request:
                self.start_after_claim = job

    def update(self):
        try:
            self.controller.tick()
            if self.start_after_claim:
                c = self.controller
                job = self.start_after_claim
                self.actions.clear()
                if c.current_map != job[0] or not c.request:
                    self.start_after_claim = None
                    if not c.request and not c.error and c.jobs.get(job) == "mine":
                        self._record(job)
            elif self.actions:
                action, job = self.actions.popleft()
                if action == "real":
                    self._switch()
                elif action == "record":
                    self._record(job)
                else:
                    self.controller.command(action, job)
        except Exception:
            self.start_after_claim = None
            self.actions.clear()
            self.controller._notice("Action interrompue. Vérifiez le stockage et la source.", True)
        self.snapshot = self.controller.state()

    def draw(self, ui):
        # Commands are executed only from the host update loop, never during rendering.
        ui.set_next_window_size(440, 540, 4)  # ImGuiCond_FirstUseEver
        action = self.view.draw(ui, self.snapshot)
        if action and not self.actions:
            self.actions.append(action)
