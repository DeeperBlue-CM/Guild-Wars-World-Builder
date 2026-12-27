# Product vision and delivery plan

**Planning document · 14 December 2026** · [Current implementation](engineering-handoff.md) · [Session datasets](session-datasets.md) · [Short overview of the current state](project-status.md)

## What a contributor should experience

A player enters a map, sees where observations are missing, presses **Start Recording**, plays normally and sees a personal contribution appear. A later reviewer can explain each trace using timestamped evidence. The player can keep the session private or choose to contribute a reviewed subset. Py4GW Reforged remains the host. The recorder, offline viewer and optional future sharing service have separate responsibilities.

The present pilot needs a planned job and a category. The target experience removes those decisions from the normal recording flow. Preserve historical jobs and their evidence while the new model is evaluated.

### Target English widget

```text
GWWB                                      Live
Plains of Jarin                   Recording  00:42

Last sample    6 NPCs or miniatures    12 enemies
Recording      Saved through 00:41     1 sample pending
Exploration    18 new cells            Range unverified

[Stop & Save]                     [Coverage Map]
```

This is illustrative copy. Counts are synthetic. At rest use **Start Recording**. Other states include **Simulation**, **Waiting for map**, **Saving**, **Saved locally**, **Incomplete recording** and **Retry save**. Keep the primary action reachable in a narrow window. Show recovery instructions beside the failure. Put advanced source, plan and diagnostic options behind **Details**. Use text and symbols alongside colors. Atlas, errors and onboarding need English too. Keep existing technical IDs stable across translations.

## Delivery sequence

| Work | Can start after | Deliverable and completion check |
| --- | --- | --- |
| R1 · Host capabilities | Now | Versioned field inventory, synthetic mixed scene and proposed session contract. Every requested field has a source or a recorded gap. |
| R2 · Unified recording | R1 contract review | One start produces a timeline spanning all supported populations. Python and Rust agree on both valid and damaged sessions. |
| R3 · English interface | Mockups can start now. Wire after R2. | A first-time user records and replays without understanding reservations. Keyboard, narrow view, unknown map, slow disk and source error are tested. |
| R4 · Exploration mask | Synthetic projection can start now. Real evidence needs R2. | Offline and widget views agree on per-floor explored cells, unknown space and gaps. |
| R5 · Community contributions | R4 and sharing review | Two authorized test contributors can merge overlapping coverage once, offline retries are safe and private traces stay local by default. |
| D1 · Dataset prototype | Synthetic work alongside R1 | [Independent reader and validation report](session-datasets.md). A frozen example is reproducible without opening the game. |

### Status · 21 December 2026

| Work | State | Evidence and what remains |
| --- | --- | --- |
| R1 | Done for review | [Capability matrix](host-capabilities.md), fixture SYN-WORLD-01, [ADR 0001](adr/0001-unified-world-session.md). Field semantics need the in-game checklist. |
| R2 | First field recordings | `gwwb-session` v1 recorder, Python and Rust readers in agreement, recovery and queue saturation tests, [pipeline benchmarks](benchmarks.md). Owner recordings on more than ten maps, including festival outposts. A false "already recording" state at game start was fixed. Decor snapshots and seasonal context ([ADR 0002](adr/0002-map-decor-and-seasonal-context.md)) need a field run. A first quality audit found split tracks from incomplete host reads, now skipped ([ADR 0005](adr/0005-incomplete-host-reads.md)); the quest log and mission progress are now kept beside each span ([ADR 0007](adr/0007-quest-and-story-progress.md)); offline linking of the remaining fragments, equipment, dialogues and the analysis of quest effects are open. Host read cost and the rest of the [field test](field-test-world-recorder.md) remain. |
| R3 | Implemented, not rendered in the host | English **GWWB — World Recorder** window, [user guide](world-recorder-ui.md). Real rendering, keyboard and reflow in Py4GW remain. |
| R4 | Offline prototype, opened from the widget | [Exploration mask](exploration-mask.md), coverage map with browser test. **Coverage Map** in the widget builds it from saved recordings and opens it. Scopes show their festival context. In-game mission map layer (walked, compass range, new) through Py4GW's overlay, with a per-recording cache ([ADR 0004](adr/0004-in-game-map-layer.md)); works in game per the owner's first check (20 December 2026); draw cost and first-read stutter not yet measured. Plane mapping, compass range and speed limit need field data. Compass and world map layers not started. |
| R5 | Tester sharing prepared | Deduplicated merge and withdrawal of coverage summaries. For the tester preview, an opt-in copy of new recordings to a synced folder the tester chose, with pause and withdrawal, and an owner-side collector that validates untrusted input ([ADR 0006](adr/0006-shared-folder-contributions.md), [tester guide](tester-guide.md)). Not yet used by a tester. No server, merge of tester coverage or reservation migration. |
| D1 | Prototype | [D1 extractor](dataset-d1.md) with fixture SYN-RUN-01, byte-identical rebuilds. Needs independent review and real sessions. |

The initial parallel work can be split between a host adapter reviewer, a UI developer, a geometry developer and a dataset developer. One maintainer coordinates the session schema. Review cross-reader compatibility before integration. No change of permissions or live deployment follows from this plan.

## R1 · Host capabilities and proposed contract

Start with [check_reforged.py](../tools/py4gw/check_reforged.py), the existing adapters and a pinned, permitted host source revision. Static declaration checks establish only the declared surface. For each field record its API, build, type, unit, clock, refresh behavior, availability, cost, privacy class, synthetic test, observed result and remaining uncertainty.

| Domain | Desired observations | Starting point and gap |
| --- | --- | --- |
| Local character | XYZ, plane, heading, velocity, target, profession, attributes, resources, build, inventory, cooldowns and available skills | Current filters deliberately exclude players. Design a dedicated local-self channel with explicit scope. Never relax the exclusion for other players. |
| Heroes, henchmen and companions | Role, local owner link, party slot, motion, effects, skills and actions | Allegiance alone cannot distinguish party roles. Require host evidence and allow unknown role. |
| NPCs, enemies, pets and summons | Profiles, equipment, movement, groups, combat state, local target and interactions | Rich NPC and enemy visits are separate. Group 6 can include miniatures. Grouping and aggro are hypotheses unless explicitly exposed. |
| Objects and map | Chests, doors, portals, gadgets, interaction state, coordinates, instance boundaries, compass and terrain | Current object path is separate. Establish which state transitions are actually observable. Terrain alone does not establish passability. |
| Combat and actions | Actor, recipient, skill, start, interrupt, completion, damage, healing, death, resurrection and conditions | Preserve source events and ordering. An animation, attempted action and confirmed effect are different observations. |
| Context | Quest transitions, dialogue openings, available choices, confirmed choices, loot and outcome | Preserve evidence scope. Avoid raw chat, free text, credentials, native handles and unrelated player data. |

**First fixture proposal, SYN-WORLD-01.** Two samples on the same floor contain self, a hero, a henchman, an unrelated player, a silent mixed-group agent, an enemy and a chest. Include a target change, an interrupted cast, a missing health value, two equal-time damage events and a disappearing actor. Follow with a gap and a map transition. The unrelated player must not enter the archive. Every unknown remains unknown. The first sighting after the gap must not silently reuse the earlier track.

## R2 · Unified recording

Propose a parent session containing independent map-instance spans with a common timeline, local tracks, profile revisions, state deltas, discrete events, quality flags and explicit breaks. Keep old visits readable. Do not combine independent historical NPC and enemy visits into a fictitious simultaneous scene.

Compare extending the v4 visit with introducing a new session manifest over versioned segments. Document the effect of each option on claims, old readers, partial recovery, deduplication and private exports. Choose after review. Keep host reads on the host thread. Let workers handle validated immutable data.

Benchmark 2 Hz against candidate higher rates including 10 and 20 Hz. Record actual sample gaps, actor counts, source time, encoding cost, UI responsiveness, queue depth, durable lag and bytes per minute. Measure event coverage separately. Select a cadence only after measuring the host. Test a long recording with segment rotation, disk pressure, a process interruption and a clean offline replay.

## R4 · Exploration mask

The design takes inspiration from a cartography overlay. Reuse the existing [map projection](../tools/py4gw/WorldBuilder/gwwb_world/map_layers.py), [local terrain importer](../tools/py4gw/WorldBuilder/gwwb_world/gwmb.py) and [coverage index](../tools/py4gw/WorldBuilder/gwwb_world/coverage.py). The current 256-unit grid indexes observed entity points. Its reachable-cell denominator is unknown. A distant NPC cannot establish that the player walked there.

| Layer | What it establishes | Suggested cue |
| --- | --- | --- |
| Unvisited or unknown | No qualifying witness in the selected scope | Dark hatch |
| Player path | Sampled positions of the local character | White line with breaks |
| Potential observation | Footprint of a supported compass radius at an observed position | Translucent outline |
| Recorded evidence | Confirmed entity, object or event observations in a cell | Solid markers by category |
| Needs another visit | Gaps, low dwell time, uncertain range or saturated source | Amber hatching |
| New contribution | Qualifying cells added by this session relative to its starting snapshot | Blue highlight |

1. Partition by map, coordinate system version, plane and relevant context. Keep an unknown plane separate. Preserve instance boundaries even if aggregate coverage merges compatible visits.
2. Store player position and, if available, compass range with units, provenance and uncertainty. Separate screen zoom, world distance and actual host visibility. When unverified, draw only supported evidence.
3. Break lines across loading, teleportation, clock gaps and floor changes. Never fill a corridor between disconnected positions. Clip against trusted bounds when available. Do not infer visibility through walls.
4. Keep distinct cell sets for traversal, potential visibility and observations. Track dwell time, independent visits and quality per layer. Define a reviewed rule for when a revisit is useful.
5. Calculate progress only against a documented reachable mask for the same scope. Use the count of qualifying reachable cells divided by total reachable cells. When the denominator is unknown or zero, show counts and **Coverage unknown**. Keep completion of recording jobs separate.
6. Verify negative coordinates, boundaries, rotation, zoom, stairs, duplicate sessions, late arrivals and unknown range with fixed geometry fixtures. Replaying a session twice must add zero new cells.

## R5 · From reservations to contributions

Let the map guide contributors toward missing and weakly observed areas. Overlap is useful for independent confirmation. Keep personal progress and collective progress separate. Reward new evidence and legitimate revisits without inflating progress from duplicate uploads.

Start with an offline merge of two synthetic contributions. Deduplicate identical visits by digest and distinguish separate runs. Store evidence references behind each cell so a withdrawn contribution can be removed and aggregates recomputed. Define conflict handling, authorization, retention, validation, abuse limits and deletion before considering a server. Offer a preview of exactly what would be shared. A coverage summary and a raw session require separate choices.

The current filesystem claim protocol remains necessary for old jobs. Retire the reservation UI only after pending submissions, ownership, archived visits and interrupted writes have a tested migration path.
