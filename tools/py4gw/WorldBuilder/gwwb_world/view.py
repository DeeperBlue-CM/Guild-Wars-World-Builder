"""French visit notebook. The host supplies PyImGui and handles returned actions."""

_TEAL = (0.43, 0.90, 0.80, 1.0)
_GOLD = (1.0, 0.81, 0.43, 1.0)
_RED = (1.0, 0.54, 0.50, 1.0)
_BLUE = (0.62, 0.80, 1.0, 1.0)
_STATUS = {
    "mine": ("À moi", _TEAL),
    "open": ("Libre", _BLUE),
    "busy": ("Réservée", _GOLD),
    "submitted": ("Déposée", _TEAL),
    "damaged": ("À vérifier", _RED),
}
_CATEGORY = {"npc": "PNJ et miniatures", "gadget": "Objets interactifs",
             "dialogue": "Dialogues", "enemy": "Ennemis non joueurs"}
_FILTERS = {None: "Toutes", "mine": "Mes visites", "open": "Libres",
            "busy": "Réservées", "submitted": "Déposées", "damaged": "À vérifier"}
_PAGE_SIZE = 4


def _label(state, number):
    name = state.get("names", {}).get(number)
    return f"{number} · {name}" if name else str(number)


def _describe(ui, job, state):
    map_id, category, context, slot = job
    label = "PNJ" if category == "npc" and state["source"] == "py4gw-reforged" else _CATEGORY[category]
    ui.text_wrapped(f"Carte {_label(state, map_id)}  ·  {label}")
    ui.text_wrapped(f"Contexte {context}  ·  Visite {slot}")


def _session(ui, state):
    if state["pending"] is not None:
        ui.text_colored(_GOLD, "Sauvegarde locale" if state.get("partial") else "Dépôt en attente")
        _describe(ui, state["pending"], state)
        if state.get("partial"):
            ui.text_wrapped("Visite interrompue. Réessayez avant de fermer. Aucun envoi.")
        if state.get("working"):
            return None
        if ui.button("Réessayer##retry"):
            return "retry", None
        return None

    ui.text_colored(_TEAL, "Visite en cours")
    _describe(ui, state["active"], state)
    minutes, seconds = divmod(state["elapsed_ms"] // 1000, 60)
    ui.spacing()
    ui.text(f"Durée  {minutes:02d}:{seconds:02d}")
    ui.text_wrapped(f"Échantillons  {state['samples']}  ·  Observations  {state['observations']}")
    if state.get("rich"):
        ui.text_wrapped(f"Profils et changements  ·  {state['events']} événements")
        if state.get("unsynced"):
            ui.text_wrapped(f"Sur disque  {state['durable']}  ·  En attente  {state['unsynced']}")
    if state.get("sample_budget"):
        used, limit = state["sample_bytes"], state["sample_budget"]
        ui.text(f"Segment {state.get('segment', 1)}  ·  {100 * used // limit} %")
        ui.progress_bar(used / limit, -1.0, 8.0, "")
        if used * 5 >= limit * 4:
            ui.text_colored(_GOLD, "Limite de taille proche")
            if state["observations"]:
                ui.text_wrapped("La visite continuera automatiquement dans le segment suivant.")
    ui.spacing()
    if state["observations"] == 0:
        ui.text_wrapped("Aucune observation à déposer pour le moment.")
        if ui.button("Annuler la visite vide##cancel"):
            return "cancel", None
    elif ui.button("Terminer et déposer##stop"):
        return "stop", None
    return None


_CONDITIONS = {
    "burning": "brûlure", "blindness": "aveuglement", "cracked_armor": "armure brisée",
    "dazed": "stupeur", "disease": "maladie", "weakness": "faiblesse",
}


def _detail(ui, data):
    count = data["total"]
    if count:
        ui.text_wrapped(f"Dernier relevé · {count} PNJ · Références de nom {data['named']}/{count}")
        if data["resolved"] is None:
            ui.text_wrapped("Libellés locaux désactivés")
        else:
            ui.text_wrapped(f"Libellés locaux résolus · {data['resolved']}/{count}")
        ui.text_wrapped(f"Modèles connus · Main principale {data['main']}/{count} · Seconde main {data['other']}/{count}")
        ui.text_wrapped(f"Contrôle de profil le plus ancien à ce relevé · {data['age_ms'] / 1000:.1f} s")
    else:
        ui.text_wrapped("Aucun PNJ retenu au dernier relevé. Visibilité inconnue.")
    for title, keys in (("Attestées au dernier relevé", data["current"]),
                        ("Attestées plus tôt seulement", data["seen"] - data["current"]),
                        ("Sans preuve sur cette visite", _CONDITIONS.keys() - data["seen"])):
        if keys:
            ui.text_wrapped(title + " · " + ", ".join(label for key, label in _CONDITIONS.items() if key in keys))
    ui.text_wrapped("Sans preuve, la présence de la condition reste inconnue.")


class View:
    """Keep only presentation choices across frames."""

    def __init__(self):
        self.status = None
        self.map_id = None
        self.page = 0
        self.show_detail = False

    def draw(self, ui, state):
        visible = ui.begin("GWWB  |  Carnet de visites##gwwb")
        try:
            if not visible:
                return None
            width, _ = ui.get_content_region_avail()
            synthetic = state["source"] == "synthetic"
            ui.text_colored(_GOLD if synthetic else _BLUE,
                            "Simulation" if synthetic else "Py4GW Reforged")
            if width >= 320:
                ui.same_line()
            ui.text("Dépôt partagé" if state["shared"] else "Dépôt local")
            if not synthetic:
                current = state["current_map"]
                if current is None:
                    ui.text_colored(_GOLD, "Carte actuelle inconnue")
                else:
                    ui.text_wrapped(f"Carte actuelle  {_label(state, current)}")
            if state["error"]:
                ui.text_colored(_RED, "Erreur")
            if state["message"]:
                ui.text_wrapped(state["message"])
            if state.get("capability_warning"):
                ui.text_wrapped(state["capability_warning"])
            if state.get("profile_summary"):
                ui.text_wrapped(state["profile_summary"])
            if state.get("profile_detail"):
                caption = "Masquer le détail" if self.show_detail else "Détail du relevé"
                if ui.button(caption + "##profile-detail"):
                    self.show_detail = not self.show_detail
                if self.show_detail:
                    _detail(ui, state["profile_detail"])
            for name, key in (("Relevé", "slowest_sample"), ("Journal", "slowest_write")):
                peak = state.get(key)
                if peak and peak["wall_ns"] >= 500_000_000:
                    phase = peak.get("phase") or ("rotation" if peak["rotation"] else "écriture")
                    ui.text_wrapped(f"{name} le plus lent · {peak['wall_ns']/1e6:.0f} ms "
                                    f"({phase}, CPU {peak['cpu_ns']/1e6:.0f} ms)")
            if "damaged" in state["jobs"].values():
                ui.text_wrapped("Certaines missions sont illisibles. Filtrez sur « À vérifier ».")
            if state.get("context_only"):
                ui.text_wrapped(f"Contextes sans entité conservés localement · {state['context_only']}. Aucun dépôt.")
            if state.get("recovered"):
                ui.text_wrapped(f"Visites partielles récupérées au démarrage · {state['recovered']}. Fin invérifiable. Aucun dépôt automatique.")
            if state.get("damaged_journals"):
                ui.text_wrapped(f"Journaux incomplets à vérifier · {state['damaged_journals']}. Consultez le dossier journal.")
            if state.get("damaged_pending"):
                ui.text_wrapped(f"Dépôts invalides ignorés · {state['damaged_pending']}. Vérifiez le dossier pending.")
            if state.get("conflicts"):
                ui.text_wrapped(f"Visites mises à part · {state['conflicts']}. Vérifiez le dossier conflicts avant toute reprise.")
            ui.separator()
            if state["active"] is not None or state["pending"] is not None:
                return _session(ui, state)
            return self._board(ui, state, width)
        finally:
            ui.end()

    def _board(self, ui, state, width):
        jobs = state["jobs"]
        refresh = ui.button("Actualiser##refresh")
        if not jobs:
            ui.text_wrapped("Aucune visite à afficher. Vérifiez le plan puis actualisez.")
            return ("refresh", None) if refresh else None

        submitted = sum(status == "submitted" for status in jobs.values())
        if state.get("can_build_atlas") and ui.button("Atlas hors ligne##atlas"):
            return "atlas", None
        if width >= 320:
            ui.same_line()
        ui.text(f"Dépôts  {submitted} / {len(jobs)}")
        ui.progress_bar(submitted / len(jobs), -1.0, 8.0, "")
        remaining = {job[0] for job, value in jobs.items() if value != "submitted"}
        ui.text_wrapped(f"Cartes restantes au plan  {len(remaining)}  ·  Couverture à vérifier")
        ui.spacing()
        status = list(_FILTERS)[ui.combo("État##status", list(_FILTERS).index(self.status),
                                        list(_FILTERS.values()))]
        maps = [None, *sorted({job[0] for job in jobs})]
        selected = maps.index(self.map_id) if self.map_id in maps else 0
        map_id = maps[ui.combo("Carte##map", selected, ["Toutes", *(_label(state, m) for m in maps[1:])])]
        if (status, map_id) != (self.status, self.map_id):
            self.status, self.map_id, self.page = status, map_id, 0
        if refresh:
            return "refresh", None

        rows = [job for job, value in jobs.items()
                if (map_id is None or job[0] == map_id) and (status is None or value == status)]
        if not rows:
            ui.text_wrapped("Aucune visite pour ces filtres.")
            if ui.button("Effacer les filtres##reset"):
                self.status, self.map_id, self.page = None, None, 0
            return None
        rows.sort(key=lambda job: (jobs[job] != "mine", job[0] != state["current_map"], job))
        pages = (len(rows) + _PAGE_SIZE - 1) // _PAGE_SIZE
        self.page = min(self.page, pages - 1)
        if pages > 1:
            ui.text(f"Page {self.page + 1} / {pages}")
            if self.page > 0 and ui.button("Précédente##prev"):
                self.page -= 1
                return None
            if self.page > 0 and self.page + 1 < pages and width >= 240:
                ui.same_line()
            if self.page + 1 < pages and ui.button("Suivante##next"):
                self.page += 1
                return None
        start = self.page * _PAGE_SIZE
        for job in rows[start:start + _PAGE_SIZE]:
            ui.separator()
            label, color = _STATUS[jobs[job]]
            ui.text_colored(color, label)
            if width >= 410:
                ui.same_line()
            _describe(ui, job, state)
            key = "-".join(map(str, job))
            if jobs[job] == "open" and ui.button(f"Réserver##claim-{key}"):
                self.status, self.page = None, 0
                return "claim", job
            if jobs[job] == "mine":
                if state["source"] == "synthetic" or state["current_map"] == job[0]:
                    if ui.button(f"Démarrer##start-{key}"):
                        return "start", job
                    if width >= 230:
                        ui.same_line()
                else:
                    ui.text_wrapped(f"Rejoignez la carte {job[0]} pour démarrer.")
                if ui.button(f"Libérer##release-{key}"):
                    return "release", job
        return None
