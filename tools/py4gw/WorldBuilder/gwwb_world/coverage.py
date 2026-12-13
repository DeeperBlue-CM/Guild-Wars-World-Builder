"""Sparse index of observed XY positions, never an estimate of visible area.

The atlas guarantees a single source and validated, planned visits. A cell
stores one witness per visit. Its occupancy is binary even across copied
visits. Unknown planes stay in their own layer and never fill known ones.
"""

from collections import defaultdict


CELL_SIZE = 256  # Source XY units. Cell i spans [256*i, 256*(i+1)).


def coverage_index(visits):
    if len({visit["source"] for visit in visits}) > 1:
        raise ValueError("A coverage index must describe one source")
    layers = defaultdict(dict)
    for index, visit in enumerate(visits):
        for sample_index, sample in enumerate(visit["samples"]):
            for obs in sample["observations"]:
                key = (visit["map_id"], visit["context"], visit["category"], obs["plane"])
                xy = (int(obs["x"] // CELL_SIZE), int(obs["y"] // CELL_SIZE))
                witnesses = layers[key].setdefault(xy, [])
                if not witnesses or witnesses[-1]["visit"] != index:
                    witnesses.append(dict(visit=index, sample=sample_index, t_ms=sample["t_ms"],
                                          local_id=obs["local_id"]))
    rows = []
    for key in sorted(layers, key=lambda k: (*k[:3], k[3] is None, k[3])):
        map_id, context, category, plane = key
        cells = [dict(i=i, j=j, evidence=refs) for (i, j), refs in layers[key].items()]
        rows.append(dict(map_id=map_id, context=context, category=category, plane=plane, cells=cells))
    return dict(version=1, cell_size=CELL_SIZE, reachable_cells=None, layers=rows)
