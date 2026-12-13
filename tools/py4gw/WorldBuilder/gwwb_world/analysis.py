"""Exploratory evidence from externally validated v1/v2 visits. No I/O or host.

Visit and sample numbers index the supplied lists. A slot identifies a planned
repeat, not proof of an independent game instance. "corroborated" only signals
distinct nearby measurements. No output is a reviewed fact.
"""

from collections import defaultdict
from math import dist, hypot


# Source units, except gap_ms. The same exploratory XY proximity is used for
# co-presence and quest comparisons. It is not a visibility or coverage radius.
_PROXIMITY = 200
_LIMITS = dict(gap_ms=3000, step=1000, return_radius=20, excursion=60,
               group_radius=_PROXIMITY, repeat_radius=100, quest_radius=_PROXIMITY)
_STATES = {"active": "active", "completed": "terminée", "absent": "absente"}


def _quests(sample):
    if sample.get("quests") is None:
        return None
    return tuple(sorted((q["id"], q["state"]) for q in sample["quests"]))


def _ref(index, number, sample):
    return dict(visit=index, sample=number, t_ms=sample["t_ms"])


def _item(visit, evidence, title, detail, **extra):
    return dict(**evidence[0], map_id=visit["map_id"], context=visit["context"],
                title=title, detail=detail, evidence=evidence, **extra)


def _gap(report, visit, ref, kind, title, detail):
    report["gaps"].append(_item(visit, [ref], title, detail, kind=kind))


def _shape(points):
    """Compare circuits by length along the route, independent of dwell time."""
    distances = [0.0]
    for a, b in zip(points, points[1:]):
        distances.append(distances[-1] + dist(a, b))
    result = []
    j = 1
    for k in range(1, 16):
        target = distances[-1] * k / 16
        while distances[j] < target:
            j += 1
        fraction = (target - distances[j-1]) / (distances[j] - distances[j-1])
        result.append([a + (b-a)*fraction for a, b in zip(points[j-1], points[j])])
    return result


def _patrol(report, visit, identity, track):
    """Detect consecutive returns to a segment's first observed location."""
    local, model, plane = identity
    refs, points = zip(*track)
    radius = _LIMITS["return_radius"]
    start = end = count = 0
    previous = None
    away = False

    def emit():
        if count >= 2:
            report["patrols"].append(_item(
                visit, list(refs[start:end+1]), f"Patrouille possible · modèle {model}",
                f"{count} circuits similaires sur le plan {plane}. "
                "La trajectoire observée ne précise ni la mission ni les points de passage imposés.",
                local_id=local, model_id=model, plane=plane, loops=count,
                end_ms=refs[end]["t_ms"], path=list(points[start:end+1])))

    for i, point in enumerate(points):
        distance = dist(points[0], point)
        if distance >= _LIMITS["excursion"]:
            away = True
        if not away or distance > radius:
            continue
        shape = _shape(points[end:i+1])
        if previous is not None and any(dist(a, b) > radius for a, b in zip(previous, shape)):
            emit()
            start, count = end, 0
        if count == 0:
            previous = shape
        end, count, away = i, count+1, False
    emit()


def _tracks(report, visit, index):
    active = {}
    previous = None
    warned = set()
    for number, sample in enumerate(visit["samples"]):
        ref = _ref(index, number, sample)
        if previous is not None:
            dt = sample["t_ms"] - previous["t_ms"]
            if not 0 < dt <= _LIMITS["gap_ms"] or _quests(previous) != _quests(sample):
                for identity, track in active.items():
                    _patrol(report, visit, identity, track)
                active.clear()
        current = {}
        for obs in sample["observations"]:
            identity = (obs["local_id"], obs["model_id"], obs["plane"])
            if None in identity:
                continue
            point = [obs["x"], obs["y"]]
            track = active.pop(identity, [])
            if track and dist(track[-1][1], point) > _LIMITS["step"]:
                _patrol(report, visit, identity, track)
                if identity not in warned:
                    _gap(report, visit, ref, "jump", f"Rupture de piste · repère {identity[0]}",
                         "Vérifier la continuité du mouvement et une éventuelle réutilisation du numéro.")
                    warned.add(identity)
                track = []
            track.append((ref, point))
            current[identity] = track
        for identity, track in active.items():
            _patrol(report, visit, identity, track)
        active = current
        previous = sample
    for identity, track in active.items():
        _patrol(report, visit, identity, track)


def _first_groups(visit, index):
    """First sighting per local ID, partitioned by a mutual distance bound."""
    seen = set()
    for number, sample in enumerate(visit["samples"]):
        clusters = defaultdict(list)
        for obs in sorted(sample["observations"], key=lambda row: (row["x"], row["y"], row["local_id"])):
            local = obs["local_id"]
            if local in seen:
                continue
            seen.add(local)
            if obs["plane"] is None or obs["model_id"] is None:
                continue
            point = (obs["x"], obs["y"])
            plane = clusters[obs["plane"]]
            for cluster in reversed(plane):
                if all(dist(point, member[0]) <= _LIMITS["group_radius"] for member in cluster):
                    break
            else:
                cluster = []
                plane.append(cluster)
            cluster.append((point, local, obs["model_id"], obs["z"]))
        for plane, groups in clusters.items():
            for cluster in groups:
                if len(cluster) < 2:
                    continue
                points, members, models, _ = zip(*cluster)
                # Offset before averaging to avoid overflow on large, nearby coordinates.
                x, y = [axis[0] + sum(v-axis[0] for v in axis)/len(axis) for axis in zip(*points)]
                signature = (visit["source"], visit["map_id"], visit["context"],
                             _quests(sample), plane, tuple(sorted(models)))
                # Local IDs are meaningful only in their own visit and sample.
                ref = dict(_ref(index, number, sample), members=sorted(members))
                # Compare the group's measurements, not filenames, timestamps,
                # local tracking numbers or unrelated observations. Preserve
                # multiplicity and distinguish unknown altitude from zero.
                measurements = tuple(sorted((model, xy, z is None, z)
                                            for xy, _, model, z in cluster))
                yield signature, (ref, (x, y), measurements)


def _groups(report, visits, clusters):
    for signature, sightings in clusters.items():
        plane, models = signature[-2:]
        first = {}
        for ref, center, measurements in sightings:
            first.setdefault(measurements, (ref, center))
        for ref, center, measurements in sightings:
            visit = visits[ref["visit"]]
            representative = first[measurements][0]
            duplicate = representative if ref != representative else None
            by_slot = {}
            if duplicate is None:
                for other, position in first.values():
                    slot = visits[other["visit"]]["slot"]
                    if slot != visit["slot"] and dist(center, position) <= _LIMITS["repeat_radius"]:
                        by_slot.setdefault(slot, other)
            evidence = [ref, *by_slot.values()]
            title = "Groupe candidat" if by_slot else "Premières vues simultanées"
            detail = (f"Première observation simultanée de {len(ref['members'])} ennemis. "
                      f"Autres mesures distinctes et proches sur des créneaux différents · {len(by_slot)}. "
                      "L’indépendance des instances et le lieu d’apparition restent à vérifier.")
            if duplicate is not None:
                title = "Premières vues · mesures identiques"
                detail = ("Ces modèles et positions figurent déjà dans le relevé. "
                          "Cette observation est conservée et exclue du décompte des répétitions.")
                report["gaps"].append(_item(
                    visit, [ref, duplicate], "Vérifier la provenance du groupe",
                    "Mesures identiques. Vérifier les sessions et les instances avant toute "
                    "conclusion sur leur indépendance.", kind="duplicate"))
            quests = signature[3]
            if not quests or any(state == "unknown" for _, state in quests):
                detail += (" Comparaison spatiale uniquement. Le contexte de quête n’est pas "
                           "suffisamment documenté pour comparer les états du monde.")
            report["groups"].append(_item(
                visit, evidence, title,
                detail, models=list(models), x=center[0], y=center[1], plane=plane,
                repeats=len(by_slot), corroborated=bool(by_slot), duplicate_of=duplicate,
                independent=None))
            if not by_slot and duplicate is None:
                _gap(report, visit, ref, "group", f"Revoir le secteur du plan {plane}",
                     f"Comparer une autre instance au même contexte près de ({center[0]:.1f}, "
                     f"{center[1]:.1f}). Vérifier la visibilité avant la première observation.")


def _speaker(sample):
    observations = sample["observations"]
    if len(observations) != 1:
        return None
    obs = observations[0]
    if obs["model_id"] is None or obs["plane"] is None:
        return None
    return obs["local_id"], obs["model_id"], obs["plane"]


def _episodes(samples, index):
    """Partition before creating links so that node and edge identity agree."""
    episode = 0
    previous, previous_point = None, None
    for i, sample in enumerate(samples):
        speaker, quests = _speaker(sample), _quests(sample)
        context = None
        point = None
        if speaker and quests is not None and all(state != "unknown" for _, state in quests):
            context = speaker, quests
            obs = sample["observations"][0]
            point = (obs["x"], obs["y"])
        # A local number can be recycled. Never rejoin an earlier conversation
        # across an interruption, changed speaker, unknown context or long jump.
        if (context is None or context != previous
                or not 0 < sample["t_ms"] - samples[i-1]["t_ms"] <= _LIMITS["gap_ms"]
                or dist(point, previous_point) > _LIMITS["step"]):
            episode += 1
        previous, previous_point = context, point
        yield episode, dict(_ref(index, i, sample), local_id=speaker[0] if speaker else None)


def _dialogues(report, visit, index):
    nodes = {}
    samples = visit["samples"]
    episodes = list(_episodes(samples, index))
    for i, sample in enumerate(samples):
        episode, ref = episodes[i]
        dialogue = sample.get("dialogue")
        # A v1 reference carries no text, choices or selection.
        ids = sorted({obs["dialogue_ref"] for obs in sample["observations"]
                      if obs["dialogue_ref"] is not None})
        for ident in ids:
            data = dialogue if dialogue and dialogue["id"] == ident else {}
            choices = data.get("choices", [])
            key = (episode, ident, data.get("text"), tuple((c["id"], c["text"]) for c in choices))
            if key not in nodes:
                nodes[key] = dict(id=ident, text=data.get("text"), evidence=[], unassigned=[],
                                  choices=[dict(**choice, selected=False, targets=[], evidence=[])
                                           for choice in choices])
            node = nodes[key]
            node["evidence"].append(ref)
            # A change of screen is observable even if the host cannot say
            # which choice was used. Keep it separate from attributed branches.
            if choices and data.get("selected") is None and i+1 < len(samples):
                after = samples[i+1]
                target = after.get("dialogue")
                same_speaker = _speaker(sample) is not None and _speaker(sample) == _speaker(after)
                if (same_speaker and target and target["id"] != ident
                        and 0 < after["t_ms"] - sample["t_ms"] <= _LIMITS["gap_ms"]
                        and _quests(sample) == _quests(after)):
                    a, b = sample["observations"][0], after["observations"][0]
                    if dist((a["x"], a["y"]), (b["x"], b["y"])) <= _LIMITS["step"]:
                        node["unassigned"].append(dict(
                            origin=ref, following=episodes[i+1][1], target=target["id"],
                            context_known=episode == episodes[i+1][0]))
            for choice in node["choices"]:
                if choice["id"] != data.get("selected"):
                    continue
                choice["selected"] = True
                choice["evidence"].append(ref)
                if i+1 == len(samples):
                    continue
                after = samples[i+1]
                target = after.get("dialogue")
                next_episode, next_ref = episodes[i+1]
                if target and target["id"] != ident and episode == next_episode:
                    if target["id"] not in choice["targets"]:
                        choice["targets"].append(target["id"])
                    choice["evidence"].append(next_ref)
    for node in nodes.values():
        ident, evidence = node["id"], node.pop("evidence")
        if node["text"] is None or any(choice["text"] is None for choice in node["choices"]):
            _gap(report, visit, evidence[0], "text", f"Libellés du dialogue {ident}",
                 "Rechercher les références de texte autorisées et vérifier la langue.")
        for choice in node["choices"]:
            if not choice["targets"]:
                _gap(report, visit, evidence[0], "branch", f"Dialogue {ident} · choix {choice['id']}",
                     "Vérifier la suite de ce choix dans le même contexte ou documenter une fin explicite.")
        report["dialogues"].append(_item(
            visit, evidence, f"Dialogue {ident}",
            f"{len(node['choices'])} choix documentés. Les liens indiquent uniquement une succession "
            "temporelle. Une suite inconnue peut aussi correspondre à une fin.", **node))


class _Footprint:
    """Observed points only. Never fill gaps between observations or across planes."""

    def __init__(self, ref):
        self.ref = ref
        self.models = defaultdict(dict)
        self.cells = defaultdict(dict)
        self.planes = set()

    def add(self, obs, ref):
        model, plane, x, y = obs["model_id"], obs["plane"], obs["x"], obs["y"]
        points = self.models[model]
        if model is not None and plane is not None:
            radius = _LIMITS["quest_radius"]
            points.setdefault((plane, x, y), ref)
            self.planes.add(plane)
            self.cells[plane, x // radius, y // radius].setdefault((model, x, y), ref)

    def nearby(self, point, required_model=None):
        """Bucket lookup is only a prefilter. Test actual XY distances as well."""
        plane, x, y = point
        radius = _LIMITS["quest_radius"]
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                bucket = self.cells.get((plane, x // radius + dx, y // radius + dy), {})
                for (model, u, v), ref in bucket.items():
                    if (required_model is None or required_model == model) and hypot(x-u, y-v) <= radius:
                        return ref
        return None


def _compare_model(report, visits, records, quest, model, unknown):
    """Require a local witness for each comparison, including contrary evidence."""
    sightings = [(ctx, s, area) for (ctx, _, s), area in records.items() if model in area.models]
    controls = [(ctx, s, area) for (ctx, _, s), area in records.items() if model not in area.models]
    radius = _LIMITS["quest_radius"]
    for context, state, origin in sightings:
        others = [area for ctx, s, area in controls if ctx != context and s != state]
        if not others:
            continue
        visit = visits[origin.ref["visit"]]
        points = origin.models[model]
        matched = {}
        for control in others:
            witness = None
            if None in control.models:
                reason = "Un modèle inconnu peut masquer l’observation recherchée."
            elif not points or not control.planes:
                reason = "Le plan de navigation manque pour au moins une des observations."
            elif not any(p[0] in control.planes for p in points):
                reason = "Les observations se trouvent sur des plans différents."
            else:
                for point in points:
                    witness = control.nearby(point)
                    if witness is not None:
                        matched.setdefault(point, {})[witness["visit"]] = witness
                        break
                reason = f"Aucun point de comparaison sur le même plan à {radius} unités ou moins."
            if witness is None:
                report["gaps"].append(_item(
                    visit, [next(iter(points.values()), origin.ref), control.ref],
                    f"Quête {quest} · modèle {model} non comparable",
                    f"{reason} Vérifier le même secteur dans les deux contextes.", kind="coverage"))
        if not matched:
            continue

        # One hypothesis per model and matched quest context. Do not combine
        # controls from distant parts of a moving entity's route.
        point = max(matched, key=lambda p: len(matched[p]))
        ref = points[point]
        negative = list(matched[point].values())
        positive, counters = [], []
        for _, observed_state, area in sightings:
            if area is origin:
                continue
            support = area.nearby(point, model)
            if support is not None:
                (positive if observed_state == state else counters).append(support)
        plane, x, y = point
        detail = (f"Modèle {model} observé avec la quête {_STATES[state]}. "
                  f"Plan {plane} · proximité XY de {radius} unités au maximum. "
                  f"Visites proches sans observation du modèle · {len(negative)}. "
                  f"Contre-exemples locaux · {len(counters)}. Visites avec incertitude · {len(unknown)}. "
                  "La proximité ne garantit pas la visibilité. Ni l’absence ni un effet de la quête "
                  "ne sont établis.")
        report["conditions"].append(_item(
            visit, [ref, *positive, *negative, *counters], f"Association à vérifier · quête {quest}",
            detail, quest_id=quest, model_id=model, category=visit["category"], state=state,
            plane=plane, x=x, y=y, counterexamples=counters, unknowns=len(unknown)))
        _gap(report, visit, ref, "condition", f"Quête {quest} · modèle {model}",
             "Comparer deux nouvelles visites du même parcours, en faisant varier "
             "seulement l’état de cette quête. Examiner les contre-exemples.")
        break


def _conditions(report, visits, cohort):
    """Contrast model sightings in comparable, distinct contexts, by tracked quest."""
    quests = sorted({q["id"] for i in cohort for s in visits[i]["samples"] for q in s.get("quests") or []})
    for quest in quests:
        comparisons = defaultdict(dict)
        unknown = set()
        for i in cohort:
            visit = visits[i]
            for n, sample in enumerate(visit["samples"]):
                states = dict(_quests(sample) or ())
                state = states.pop(quest, None)
                if state not in _STATES or "unknown" in states.values() or not sample["observations"]:
                    unknown.add(i)
                    continue
                ref = _ref(i, n, sample)
                key = (visit["context"], visit["slot"], state)
                records = comparisons[tuple(states.items())]
                if key not in records:
                    records[key] = _Footprint(ref)
                for obs in sample["observations"]:
                    records[key].add(obs, ref)
                    if obs["model_id"] is None or obs["plane"] is None:
                        unknown.add(i)
        for records in comparisons.values():
            if len({ctx for ctx, _, _ in records}) < 2 or len({s for _, _, s in records}) < 2:
                continue
            for model in sorted({m for area in records.values() for m in area.models if m is not None}):
                _compare_model(report, visits, records, quest, model, unknown)


def evidence_view(visit):
    """Keep the original file intact. This Reforged adapter cannot report either claim."""
    if visit["source"] != "py4gw-reforged" or visit["version"] == 1:
        return visit
    samples = []
    for sample in visit["samples"]:
        dialogue = sample["dialogue"]
        if dialogue and dialogue["selected"] is not None:
            sample = dict(sample, dialogue=dict(dialogue, selected=None))
        quests = sample["quests"]
        if quests and any(q["state"] == "absent" for q in quests):
            sample = dict(sample, quests=[dict(q, state="unknown") if q["state"] == "absent" else q
                                          for q in quests])
        samples.append(sample)
    return dict(visit, samples=samples)


def analyze(visits: list[dict]) -> dict:
    """Return JSON-ready, unreviewed candidates and concrete follow-up tasks."""
    report = dict(version=1, thresholds=dict(_LIMITS), patrols=[], groups=[], conditions=[],
                  dialogues=[], gaps=[])
    clusters = defaultdict(list)
    cohorts = defaultdict(list)
    originals = visits
    visits = [evidence_view(visit) for visit in originals]
    for index, visit in enumerate(visits):
        cohorts[visit["source"], visit["map_id"], visit["category"]].append(index)
        previous = None
        warned = set()
        for number, sample in enumerate(visit["samples"]):
            ref = _ref(index, number, sample)
            if sample != originals[index]["samples"][number]:
                _gap(report, visit, ref, "source_claim", "Déclaration non corroborée",
                     "L’adaptateur Reforged actuel ne confirme ni une absence de quête ni un choix "
                     "de dialogue. La valeur déclarée reste dans le fichier, inconnue pour l’analyse.")
            if previous is not None and not 0 < sample["t_ms"] - previous["t_ms"] <= _LIMITS["gap_ms"]:
                _gap(report, visit, ref, "time", "Chronologie à vérifier",
                     f"Vérifier l’intervalle de {previous['t_ms']} à {sample['t_ms']} ms avant "
                     "de relier les observations.")
            previous = sample
            if ("quest" not in warned and (sample.get("quests") is None or
                                           any(q["state"] == "unknown" for q in sample["quests"]))):
                _gap(report, visit, ref, "quest", "État de quête inconnu",
                     "Documenter les quêtes suivies et leur état pour ce contexte.")
                warned.add("quest")
            for field, title in (("model_id", "Modèle inconnu"), ("plane", "Plan inconnu")):
                if field not in warned and any(obs[field] is None for obs in sample["observations"]):
                    _gap(report, visit, ref, field, title,
                         "Vérifier ce champ à la source avant de rapprocher les pistes.")
                    warned.add(field)
        if visit["category"] in ("npc", "enemy"):
            _tracks(report, visit, index)
        if visit["category"] == "enemy":
            for signature, sighting in _first_groups(visit, index):
                clusters[signature].append(sighting)
        if visit["category"] == "dialogue":
            _dialogues(report, visit, index)
    _groups(report, visits, clusters)
    for cohort in cohorts.values():
        _conditions(report, visits, cohort)
    return report
