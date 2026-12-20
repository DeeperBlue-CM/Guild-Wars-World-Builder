# ADR 0002 · Map decor snapshots and seasonal context

**Status:** accepted for implementation, field review pending · **Date:** 20 December 2026 · **Base:** `7c47ac6` · **Related:** [ADR 0001](0001-unified-world-session.md), [world-session.md](../world-session.md)

## Context

The owner recorded a festival outpost during Wintersday 2026 and asked that festival NPCs and decorations be kept, but kept apart from the regular population of the same place.

- A world session records agents only: characters, NPCs, gadgets and items. Decorations (trees, lights, festival props) are not agents, so they were not recorded.
- Py4GW Reforged lists map props in two ways. `PyMap.GetProps()` is a documented binding with prop id, position, interactive flag and record count. The Py4GW `MapContext` facade exposes the props array with index, position, rotation, a model file id, appearance and animation bits. Nothing shows that the two id spaces match.
- Guild Wars serves some outposts under a separate map id during a festival. For example, Kamadan is 449, and its Wintersday variant is 819. Py4GW Reforged keeps a table `map_variants_to_base` from each variant to its regular map. The owner's festival recording is on such a variant map.
- Session files are immutable and content-addressed (ADR 0001). Changing the gwwb-session v1 rows would break strict readers in Python and Rust.

## Decision

1. **Decor is a separate private file, not part of the session.**
   - When a recording opens a span on a map it has not yet captured in this recording, the recorder reads the decor once, on the host thread. It writes the bytes from the disk worker as `<sessions>/<source>/maps/<sha256>.json`, format `gwwb-map-props` v1.
   - The snapshot names the session id, span number, span time, map id and read duration.
   - It keeps the two host readings side by side, as `native` and `context`, each with a status: `ok`, `truncated`, `unsupported` or `error`.
   - Non-finite numbers are `null`. More than 50,000 props per reading is `truncated`.
   - A failed decor read is counted and shown in Details. It never ends or alters the recording.
2. **Seasonal context comes from the host's variant table, never from the calendar.**
   - Inside Py4GW, the widget copies the table, with an event label derived from host map names, to `<home>/host/map-variants.json`, format `gwwb-map-variants` v1.
   - Offline tools classify each map:
     - `event`: a listed variant, with its event label or null;
     - `regular`: the base map of a listed variant (`host_map_variant`), or a map the table never lists (`no_known_variant`, weaker because the table may be incomplete);
     - `unknown`: no map id, or no table on this computer.
3. **Festival observations never enter the regular baseline.**
   - Population and coverage outputs group by `(base map, context)`.
   - An `event` group is reported beside the `regular` group of the same place and flagged `in_regular_baseline: false`.
   - Models seen in an event group but not in any regular session of that place are listed as an inference (`not_seen_in_regular`), with its basis, because absence is not proof.
4. **The gwwb-session v1 format does not change.** Existing sessions, including the festival recording made before this change, get their context offline from their manifest's span map ids. They have no decor snapshot, and the reports say so.

## Alternatives considered

| Option | Benefit | Cost or risk | Outcome |
| --- | --- | --- | --- |
| A. Add a `props` row or span field to gwwb-session v1 | One file per recording | Breaks the strict Python and Rust readers, or needs v2 for a static, per-map payload repeated in every session | Rejected |
| B. Separate decor snapshot per map and recording (this ADR) | No format change, idempotent, readable alone | One more private file family to list and back up | **Chosen** |
| C. Decide the season from the recording date | No host table needed | Sessions carry no wall date. Event dates vary by year. A calendar guess would label regular maps as festive | Rejected |
| D. Merge the `native` and `context` readings by position | One list | Invents an identity link nobody verified | Rejected until a field check shows the ids match |
| E. Capture full prop collision geometry (`GetPropGeometry`) | Shapes for rebuilding decor | Potentially large, and slow on the host thread. Not needed to tell decor apart | Deferred: a later, opt-in, chunked capture |

## Consequences

- Snapshots and the variant table are game-derived. They stay under `%LOCALAPPDATA%/GWWB`, never in Git, issues or shared folders. Tests use invented ids only (SYN-DECOR-01, SYN-CONTEXT-01, SYN-SEASON-01).
- The decor read costs host time once per map entry. The reading time is stored and shown as "slowest read" in Details. It must be checked in the field on a crowded outpost before any change to when it runs.
- `tools/py4gw/population_report.py` writes a private JSON with model ids and prints counts only.
- The coverage map shows each scope's context. An event variant and its regular map are already separate scopes because their map ids differ.
- Open, partly answered: whether `model_file_id` or the facade's `file_id` identifies a decor model across maps, and whether `prop_id` and `prop_index` match. Both stay raw. In 10 field snapshots (20 December 2026), `file_id` was shared by props that look alike, while `model_file_id` was nearly unique per prop. The native and context readings agreed row by row. The population report now compares decor by `file_id` and states that basis ([ADR 0005](0005-incomplete-host-reads.md)). Whether `file_id` is stable across maps still needs the post-festival comparison.

## Privacy review checklist

- [x] No player data: decor and the variant table describe maps, not people.
- [x] No new upload or sharing path. Files stay in the private data root.
- [x] Original sessions untouched. The festival recording was also copied, byte-identical and read-only, to a private archive folder under `%LOCALAPPDATA%/GWWB/archive/` on the owner's computer.
- [x] Unknown stays null. An empty decor list with status `ok` is the only "zero props" statement.
