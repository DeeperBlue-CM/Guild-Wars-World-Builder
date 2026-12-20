# Exploration mask and coverage summary · `gwwb-coverage` version 1

**Specification · 14 December 2026** · [Roadmap R4 and R5](roadmap.md#r4--exploration-mask) · [World session](world-session.md) · Code: [`exploration.py`](../tools/py4gw/WorldBuilder/gwwb_world/exploration.py), [`world_coverage.py`](../tools/py4gw/WorldBuilder/gwwb_world/world_coverage.py), [`coverage_map.py`](../tools/py4gw/coverage_map.py)

The exploration mask turns decoded world sessions into per-floor cell layers. The coverage summary is the small, shareable form of those layers. Both are computed offline, with the standard library only, from synthetic or local data. Nothing is uploaded. Every threshold below is **provisional** and unverified in game.

## Scope and grid

- A **scope** is one `(map_id, plane)` pair. `plane` is the host value from the agent state. It is not a floor number and is not assumed to equal a pathing `zplane`. An unknown map or plane (`null`) is its own scope and never fills a known one.
- Cells are squares of `cell_size` host XY units from `origin`. Cell `(i, j)` spans `[ox + i·s, ox + (i+1)·s) × [oy + j·s, oy + (j+1)·s)`. The default is 256 units from `(0, 0)`, the same grid as the observed-point [coverage index](../tools/py4gw/WorldBuilder/gwwb_world/coverage.py).

## Layers

| Layer | Rule | Establishes |
| --- | --- | --- |
| Traversed | Cell of every sampled `self` position, plus every cell crossed by the straight segment between two consecutive samples of the same `self` track, span and known plane, when `0 < Δt ≤ max_step_intervals × interval_ms` and `distance ≤ max_speed × Δt`. A segment through a grid corner skips the two side cells. | The local character was sampled there or plausibly walked through. |
| Potential | Cells lying **entirely** inside the span's compass radius around a `self` sample. Provenance is the span's `compass.status`. A `null` radius, or a radius above `max_potential_radius_cells` cells, gives no potential cells and provenance `unknown`. | Possible visibility only. A declared radius is a host constant, not verified visibility. |
| Observed | Cell of every non-`self` track position, by kind, in the scope of that track's own plane. | Something was recorded there. Never proof that the player walked there. |
| Dwell | For each connected step, `Δt` is credited to the cell of the earlier sample. A lone sample has zero dwell. | Time spent, per contribution. |

Paths are **never** connected across a `break` row, a span, a plane change, a change of `self` track, an unknown plane, a step that is too long or a step that is too fast. A rejected step flags both end cells `gap`. A `gap`, `clock` or `source_error` break flags the last `self` cell before it and the first `self` cell after it. `loading`, `map_change`, `instance_reset` and `stop` do not. Any risk flag (`possibly_full`, `array_full`, `competing_reader`, `unsupported`) in a frame flags its traversed and observed cells `source_risk`. Flags qualify evidence but are never evidence themselves.

### Derived layers

These are recomputed from the summary and never stored.

- **Needs another visit.** A cell needs another visit when it has at least one of these reasons: `map_unknown`, `plane_unknown`, `low_dwell` (traversed with total dwell below `low_dwell_ms`), `gap`, `source_risk`, `range_unverified` (potential only, with no traversal, no observation and no `verified` range). `low_dwell`, `gap` and `source_risk` are cleared once at least `confirmations` independent contributions traversed the cell and their total dwell reaches `low_dwell_ms`. Map and plane reasons are never cleared.
- **New contribution.** Cells traversed or observed in the current summary but neither traversed nor observed in the same scope of the baseline summary. Without a baseline, the snapshot is empty. Replaying or merging the same session again adds zero cells.
- **Coverage.** A percentage exists only against a reachable mask for the **same scope**: `traversed ∩ reachable / reachable`. Otherwise the status is `unknown` and only counts are shown. Reasons: `map_unknown`, `plane_unknown`, `no_reachable_mask`, `plane_unmapped`, `empty_mask`, `plane_mismatch` (more than `mismatch_ratio` of traversed cells fall outside the mapped mask). Recording-job completion is unrelated.

### Reachable mask

`reachable_cells(planes)` rasterizes pathing trapezoids per `zplane`. It accepts dicts or objects with `zplane` and `trapezoids`, each trapezoid having `XTL`, `XTR`, `YT`, `XBL`, `XBR`, `YB` (corners `(XBL,YB)`, `(XBR,YB)`, `(XTR,YT)`, `(XTL,YT)`). A cell is reachable when it overlaps a trapezoid with positive area, which keeps the denominator conservative. Planes are never merged, even where they overlap in 2D. The relation between agent `plane` and pathing `zplane` is an explicit `plane_map` list of `[agent_plane, zplane]` pairs. Without a mapping, coverage stays unknown.

The CLI reads a private local file `{"format":"gwwb-pathing","version":1,"maps":[{"map_id":…,"plane_map":[[0,0]],"planes":[{"zplane":0,"trapezoids":[…]}]}]}`. Pathing derived from the game is a game asset: keep it out of Git, logs and indexes. Tests use invented trapezoids only.

## Provisional thresholds (`rules`, version 1)

| Rule | Value | Basis |
| --- | --- | --- |
| `max_speed` | 1000.0 units/s | About 3.5 times the community-reported base run speed (~288 units/s). Faster steps are treated as teleports or bad samples. |
| `max_step_intervals` | 3 | Same factor as the recorder's span gap rule. |
| `low_dwell_ms` | 1000 | Two samples at the 2 Hz default. |
| `confirmations` | 2 | Independent contributions needed to clear gap, risk and dwell reasons. |
| `max_potential_radius_cells` | 64 | Bounds work per sample. A larger radius counts as unknown. |
| `mismatch_ratio` | 0.1 | Traversed cells allowed outside the mapped reachable mask. |

The rules are copied into every summary. A change of any value is a new rules version, and summaries computed with other rules are rejected rather than merged. Recompute them from the sessions.

## Summary format

Canonical JSON: sorted keys, no whitespace, no NaN. Cells sorted by `(i, j)`, scopes by map then plane with unknowns last, contributions by digest.

```json
{"contributions":[{"digest":"<sha256 of manifest bytes>","status":"complete"}],
 "format":"gwwb-coverage","grid":{"cell_size":256,"origin":[0,0]},
 "rules":{"confirmations":2,"low_dwell_ms":1000,"max_potential_radius_cells":64,"max_speed":1000.0,"max_step_intervals":3,"mismatch_ratio":0.1,"version":1},
 "scopes":[{"map_id":7,"plane":0,
   "cells":[{"i":-4,"j":0,"traversed":[0],"potential":[0],"observed":{"ally":[0]},"dwell_ms":[[0,1000]]}],
   "potential":{"declared":[0]},
   "counts":{"cells":1,"confirmed":0,"needs_revisit":0,"observed":1,"observed_kinds":{"ally":1},"potential":1,"traversed":1}}],
 "version":1}
```

- Numbers in cell lists are indexes into `contributions`. They are the evidence references behind each cell.
- Empty cell fields are omitted. `counts` are derived. A reader rebuilds the whole summary from its evidence and rejects it, without echoing content, unless the bytes match exactly.
- There are no timestamps, no ordering, no trajectories, no track identifiers, no session identifiers, no models and no names. The digest names the manifest so that a contributor can withdraw it. It does not reveal the session identifier, but anyone holding the manifest can match it.
- Dwell totals per cell remain in the summary. They are durations, not times, but they are personal behaviour. Review them before any wider sharing.

### Merge and withdrawal

`merge(summaries)` splits every summary back into per-contribution evidence and rebuilds the aggregate. An identical digest counts once. The same digest with different evidence is a conflict and is rejected. Different digests are separate runs, even from the same person, because contributors are not identified. The grid and the rules must match. `withdraw(summary, digests)` removes contributions and recomputes every aggregate. Withdrawing an absent digest changes nothing, so offline retries are safe.

## Coverage map

```text
python -B tools/py4gw/coverage_map.py SESSION.json [SUMMARY.json …] [--baseline BASE.json]
       [--pathing PATHING.json] [--context-file VARIANTS.json] [--withdraw DIGEST …] [--allow-partial]
       [--summary OUT.json] [--html OUT.html]
```

Inputs can be session manifests or coverage summaries. They are merged offline. Partial sessions are refused unless `--allow-partial` is given. The output is one summary and one standalone English HTML page, without network access, external scripts or a generation timestamp. Identical inputs give identical bytes.

The build and the page live in `gwwb_world.world_coverage`, standard library only, so that the widget can build the same map without the CLI. `coverage_map.py` is a thin command line over it.

### Local folder build (widget)

`build_local_map(sessions_root, out_dir, *, context_of=None, pathing=None, max_sessions=500)` reads one local source folder, `<home>/sessions/<source>`:

- every `saved/<sha256>.json` as a complete session, then every `partial/<sha256>.json` as partial evidence, each list in name order. Other files are ignored. At most `max_sessions` manifests are read; the rest are counted in `omitted`.
- A session that cannot be read (damaged manifest, missing segment, partial manifest in `saved/`) is skipped and counted in `skipped`. It never blocks the others. A partial manifest whose session also has a saved manifest is counted in `omitted` and not read twice.
- `pathing` is a private gwwb-pathing file or the masks from `read_pathing`. An unreadable pathing file leaves coverage unknown instead of failing.
- It writes `coverage-map.html` and `coverage-summary.json` in `out_dir` (temporary file, then replace) and returns `state` (`ok` or `empty`), both paths, `sessions` read, `skipped`, `omitted`, `scopes` and `pathing`. With no readable session it still writes the **No exploration recorded yet** page. It raises `ValueError` with the constant message `The coverage map could not be written.` only when the outputs cannot be written. Input files are only read.

For the same folder content the bytes equal those of the CLI run on the same manifests with `--allow-partial`.

### Mission map layer (widget)

`gwwb_world.world_overlay` turns the same evidence into three flat layers for the game's mission map, merging every plane of a map:

- `walked` is the cells with traversal;
- `compass` is the cells with potential only;
- `new` is the cells walked in the recording in progress and absent from `walked`.

`read_history(sessions_root, map_id, *, max_sessions=500, cache_dir=None)` reads the saved manifests whose spans list the map, then partial ones as `build_local_map` does. It keeps `walked`, `compass`, `sessions`, `skipped`, `omitted`, `cached` and `read_ms`. With `cache_dir`, each saved recording is scanned once and its cells per map are kept as `gwwb-map-layer-cache` v1. A cache with another grid or rules version is ignored and rebuilt.

`LiveTrail` applies the step rules above to the recorder's last local-character sample: no corridor across a jump, a long silence, a plane change, an unknown plane or another track.

`rectangles(cells)` merges cells into deterministic rectangles, at most 20,000, and reports truncation. `polygons` converts them to host units. Drawing is in `world_overlay_host` ([ADR 0004](adr/0004-in-game-map-layer.md)).

### Map context (event variants)

Some maps exist in an event variant, for example a town decorated for a season, with its own map id. Because the ids differ, the variant and the regular map are always **separate scopes** and are never merged. A context only labels them.

`context_of(map_id)` is an optional callable supplied by the caller. It returns `None` or `{"kind": "event" | "regular" | "unknown", "event": str | null, "base_map_id": int | null, "basis": str}`. A malformed value, a raising lookup, a `regular` or `unknown` context with an event or a base, or an event whose base is the map itself is dropped and the scope keeps `context: null`. Every scope of the report carries `context`.

The CLI reads `--context-file`, a local `{"format":"gwwb-map-variants","version":1,"variants":[{"map_id":819,"base_map_id":449,"event":"Wintersday"}]}` (map ids are integers above 0, `event` is printable text of at most 64 characters or `null`). `context_from_variants(document)` turns it into `context_of`: a listed variant is `event` with basis `host_map_variant`; a base of any variant is `regular` with basis `host_map_variant`; any other known map id is `regular` with basis `no_known_variant`, which is an assumption from the list, not an observation; an unknown map id has no context. An invalid file exits with status 2 and a constant message. The ids above are examples, not reviewed values.

The page adds the context to the selector label (`Map 819 · Wintersday variant of map 449 · plane 0`, `Map 449 · regular · plane 0`) and to the info panel. Without a usable context, or with kind `unknown`, the label is unchanged and the info panel says **Season unknown**.

The page shows one scope at a time with a map and plane selector and six layer toggles. **Unvisited or unknown** uses a dark hatch, over reachable cells when a mask exists. **Player path** uses a white line with dark casing, with dots at every break. **Potential** uses a translucent fill with a dashed outline. **Observations** use Okabe-Ito colours and a distinct shape per kind. **Needs another visit** uses amber hatching, fainter when the only reason is the unverified range. **New contribution** is blue. Each layer also has a text legend, counts, a reason list and a canvas description. Without a denominator, it shows **Coverage unknown** and never a percentage. Other states are **No exploration recorded yet** and a constant read error. The CLI exits with status 2, writes no summary and never echoes file content.

## Privacy

- A raw session, the HTML map and the coverage summary are three separate choices. The HTML map is private by default. It can contain the recorded path and the reachable mask, and says so.
- The summary contains cells and evidence references only. It is written locally and is never uploaded automatically. Partial sessions enter only on explicit request.
- Pathing, terrain and textures from the game must never be committed.

## Still to verify in game

1. Relation between agent `plane` values (0 and 54–61 seen so far) and pathing `zplane`. Until that is reviewed, every mapping is manual and coverage on real maps stays unknown.
2. Compass radius: 5000 units is a community constant with status `declared`. Visibility through walls, terrain and stairs is not modelled.
3. Actual movement speeds, including speed boosts, knock-back and shadow steps, to review `max_speed`.
4. Whether host XY units and pathing units share axes and origin on every map, including negative coordinates and rotated views.
5. Whether `GetPathingMaps()` trapezoids cover every walkable area (doors, gadgets, instance boundaries) and are stable across builds.
6. A useful revisit rule once real dwell and gap distributions are known. The widget and the offline map must agree on the same summary.
