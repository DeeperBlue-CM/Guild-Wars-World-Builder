# ADR 0007 · Quest log and story progress beside each span

**Status:** accepted, 21 December 2026. The owner asked for the player's quests to be recorded. Field check pending.

## Context

Quests and story progress change what a map contains:

- In Kaineng, after the arrival mission, the primary quest sends the player to the emperor and most enemies disappear from the area.
- During **Winds of Change**, the Factions campaign quests replace the enemies of many Cantha maps, not only the map the quest names.
- Other campaigns have the same kind of quests. The effect often lasts after the quest has left the quest log.

To learn **which quest changes what**, every recording needs the player's quest state and story progress, as the host reports them, at the time of each part of the recording. A recording without that context cannot separate "this map has fewer enemies" from "this player was on that quest".

Py4GW Reforged exposes (see [host capabilities](../host-capabilities.md)):

- the quest log: `Quest.GetQuestLog()`, one `QuestData` per quest with `quest_id`, `log_state`, `map_from`, `map_to`, `marker_x/y`, `is_completed`, `is_primary`, `is_area_primary`, `is_current_mission_quest`, plus quest, NPC and location **text**;
- the active quest: `Quest.GetActiveQuest()`;
- story progress: `Player.GetMissionsCompleted()`, `GetMissionsBonusCompleted()` and their hard-mode versions, as lists of 32-bit words. The host returns `[]` when its context is missing.

The client does not list quests completed in the past: once done, a quest leaves the log. The mission bitmaps are the only host trace of earlier progress.

## Decision

1. **Record the whole quest log, not only the quests that name the current map.** A quest such as Winds of Change changes maps it does not name. Each entry keeps a `here` flag: `true` when `map_from` or `map_to` is the current map. Analysis can filter; it could not recover what was dropped.
2. **Numbers only.** Quest id, log state, `map_from`, `map_to`, marker position, the four flags, `here`, the active quest id, and the four mission bitmaps as raw words. No quest, NPC, location, description or objective text. Names can be looked up later from the id.
3. **A side file per change, as for the span clock (ADR 0003, option D).** `<sessions>/<source>/progress/<sha256>.json`, format `gwwb-progress` v1, keyed by session, span and session time `t_ms`. The session format does not change.
4. **When.** At every span start, then every 5 s while the span is open (`PROGRESS_CHECK_MS`), a record is written only if the content differs from the last record of that span. Accepting or finishing a quest mid-recording is therefore dated to within 5 s.
5. **Unknown is never empty.** `quest_log` and `missions` each carry a status: `read`, `unavailable` (no host part) or `error` (the call failed). Only `read` carries values. An empty log read from the host is a real empty log. Empty mission bitmaps from the host mean its context was missing: `unavailable`. Malformed values become `null` field by field; an entry without a valid id is left out.
6. **Never ends a recording.** A failed read or write is counted (**Details → Technical details → Quest context**) and the recording continues.
7. **Sharing asks again.** Shared recordings now include these files. The consent version becomes 2 ([ADR 0006](0006-shared-folder-contributions.md)): a tester who agreed to version 1 sees sharing stopped until they read the new list and agree again. Recordings saved in between stay private. The collector validates `progress/` files like the clock files, against an accepted recording.

## Record

```json
{"format":"gwwb-progress","version":1,"source":"py4gw-reforged","session":"<32 hex>","span":1,"t_ms":0,
 "map_id":430,"quest_log":"read","active":4,
 "quests":[{"id":4,"state":2,"map_from":430,"map_to":431,"marker":[120.5,-48.25],"completed":false,
            "primary":true,"area_primary":false,"mission":false,"here":true}],
 "missions":"read","completed":[5,0,2147483648],"bonus":[0,0,0],"completed_hm":null,"bonus_hm":null}
```

Canonical JSON (sorted keys, no spaces), at most 32 KiB, 64 quests and 64 words per bitmap. The file name is the SHA-256 of its bytes. Two different records at the same session, span and time are a conflict: that span reads as unknown.

## Alternatives

- **A. Quests naming the current map only.** Smaller and closer to the first request. Rejected: it misses region-wide quests such as Winds of Change, the case that motivated this ADR.
- **B. A `gwwb-session` v2 with quest rows.** Exact timing per sample, one file. Rejected for now: a new session version for every reader, while the side file needs none, as ADR 0003 chose for the clock.
- **C. Quest text.** Easier to read by eye. Rejected: game text and possibly localised, larger, and not needed to compare recordings.
- **D. Read only at span start.** Cheapest. Rejected: quests accepted or completed inside a map would be missed until the next map change.

## Consequences

- Each recording can be grouped by quest state and story progress. Comparing recordings of the same map with different states shows which quest changes which population. That analysis is not written yet.
- The decoding of the mission bitmaps (which bit is which map or mission) is not verified. Raw words are kept so a later reader can decode them.
- The meaning of `log_state`, and whether a marker of `0, 0` means "no marker", is not verified. Values are kept as the host gives them.
- The host read cost is measured as **slowest read** in Technical details; at one read per 5 s it is expected to be small.
- Quest state is personal game progress. The files stay private like recordings, and are shared only after the tester agrees to the list that names them.

## Tests

SYN-PROGRESS-01 (`tests/py4gw/test_world_progress.py`): numbers-only reading and the `here` flag; unknown versus empty; malformed host values; round trip, index and conflicts; field checks; records at span start and on change only, again on a new span; a failing reader never stops a recording; Technical details; progress files shared with their recording; an older agreement stops sharing until renewed, and recordings saved before renewing stay private. SYN-COLLECT-01 covers `progress/` files in the collector.

## Privacy checklist

- No text from the host is written. Tests feed invented names and check they never reach the file.
- No new upload path: files leave the computer only through ADR 0006 sharing, after consent version 2.
- Files are private like recordings: never in Git, issues or public fixtures.
