# ADR 0005 · Incomplete host reads and track fragments

**Status:** accepted by the owner ("Yes, fix them", 20 December 2026), field check pending · **Date:** 20 December 2026 · **Base:** `c7475a7` · **Related:** [ADR 0001](0001-unified-world-session.md), [ADR 0002](0002-map-decor-and-seasonal-context.md), [world-session.md](../world-session.md)

## Context

The first quality audit of the owner's recordings (12 private sessions, aggregates only, `tools/py4gw/session_audit.py`) found:

- **Whole samples with no agent at all.** This happened 11 times across the sessions, 6 of them in one 20-minute outpost visit. The map was ready, the cadence was normal and the controlled character itself was missing. Each such sample was written as an empty frame, so every track ended and restarted one sample later under a new id. In that visit the character alone became 7 tracks.
- **Single agents missing for a sample or a few.** They leave the host arrays and come back. The `world_book` identity rule then opens a new track, as it was written to do.
- **Counts of tracks taken as counts of NPCs.** The population report counted tracks. In the outpost above, it counted 545 NPC tracks where at least 79 NPCs were present together.
- **Decor model ids.** The raw `model_file_id` was nearly unique per prop: 398 values over 425 props in one outpost. The MapContext facade's `file_id` was shared, with 34 to 288 values per snapshot. The two decor readings, native and context, agreed row by row in all 10 snapshots.

An empty read with the character missing is not evidence of an empty world. Writing it as one breaks identity and inflates every count downstream.

## Decision

1. **An incomplete read is skipped, not written.**
   - The Reforged source raises `IncompleteSample` when the host names a controlled character that the agent arrays do not list.
   - The recorder writes nothing for that sample. The span and every track continue, and the read is retried after a fifth of the interval.
   - The count is shown in Details as "Incomplete host reads skipped".
   - If the reads stay incomplete, the existing gap rule ends the span (`gap`, more than 3 intervals). A long dropout is never bridged.
   - The session format is unchanged. A skipped sample leaves a hole in the frame times: missing data, never an empty frame.
2. **Tracks are not individuals.**
   - The population report (format v3) adds `at_least` per model: the most tracks of that model present together in one sample. Its sum over known models is a lower bound on individuals, never an estimate.
   - An unknown model gives no lower bound.
3. **Decor models are compared by `file_id`.**
   - The report's decor inference for festival variants lists the `file_id` values absent from every baseline snapshot of the regular map, and states its basis.
   - The raw `model_file_id` stays stored, unchanged.
   - A failed or unsupported reading counts as unknown decor, not as zero props.
4. **The audit is a tool.**
   - `tools/py4gw/session_audit.py` reads recordings without writing anything and prints counts only.
   - Its two inferences are labelled: likely fragments, and the lower bound.

## Alternatives

| Option | For | Against | Verdict |
| --- | --- | --- | --- |
| A. Skip incomplete reads (chosen) | Fixes the dominant cause at the source. No format change | Needs the host to name the controlled character. A read that is incomplete in another way is not detected | Accepted |
| B. Bridge any single missing agent in `world_book` | Would also join the single-agent dropouts | Breaks the identity rule of ADR 0001: a handle reused for another agent of the same model would merge two NPCs into one | Rejected for capture |
| C. Link fragments offline (same model, short gap, short distance) | No capture change. Also works on old recordings | It is an inference. It must stay a separate, labelled layer over the observed tracks | Deferred: next step, with its own tests |
| D. Break the span on an empty read | Honest about the hole | Still splits every track, and floods the file with short spans | Rejected |

## Consequences

- New recordings keep one track per agent through host dropouts that last a single sample. Earlier recordings are unchanged and keep their fragments. The audit and the report's lower bound make those fragments visible.
- Single-agent dropouts still split tracks. In the audit they were about 167 of the 717 likely fragments. Option C addresses them offline.
- The population report's JSON moves to v3. It is private output and nothing reads it automatically.
- Still open, not fixed by this ADR:
  - **Equipment.** It stays unknown on this host: Py4GW declares `ItemDataStruct.type` 4 bytes wide, so the indexed table is unreadable.
  - **`casting_skill`.** It is always null, even while an agent is casting.
  - **Dialogues and quests.** The Reforged source does not capture them.
  - **Decor ids across maps.** Whether `file_id` is stable from one map to another needs the post-festival comparison.

## Tests

SYN-INCOMPLETE-01 (`test_world_reforged.py`), SYN-REID-01 (`test_world_decor.py`) and SYN-AUDIT-01 (`test_session_audit.py`), all on invented data.

## Privacy review checklist

- [x] No recording was changed. The audit opens files read-only.
- [x] The printed audit holds counts and field names only: no model id, position, name, session id or path (tested).
- [x] No new file under the private data root, and no new upload or sharing path.
