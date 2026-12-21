# Recorder and atlas · engineering handoff

**14 December 2026 · recorder [3ab4a52](https://github.com/DeeperBlue-CM/Guild-Wars-World-Builder/commit/3ab4a527b3215a1a7bf7e11fe795bdc5ffbf9fd0)** · [Start here](../CLAUDE.md) · [Roadmap](roadmap.md) · [Dataset design](session-datasets.md)

GWWB records evidence about the Guild Wars world. The contributor runs a Python widget inside Py4GW Reforged. The widget can record one category per visit and generate an offline, interactive HTML atlas. The Rust kit checks visits independently. A developer can reproduce the full synthetic workflow without a game client. External launchers, native libraries and desktop shortcuts are outside this source distribution.

## What has actually worked

| Evidence | Result | Limit |
| --- | --- | --- |
| Offline checks in the clean publication checkout | 39 Rust and 294 Python tests passed. The Windows atlas and UX checks passed in Edge. | Host doubles and synthetic data cannot establish completeness in game. |
| Owner-run pilot | Seven complete Reforged visits out of eight planned jobs across maps 280 and 430. The rebuilt atlas matched the validated rich frames for all seven visits. | A plan completion fraction says nothing about the percentage of land explored. |
| Before the silent-agent fix | In one 81-sample NPC visit, 72 samples were empty. Each of the three tracks began with a dialogue. | The missing records cannot be recovered from the atlas. |
| After the fix, Plains of Jarin | Two NPC visits of 14.031 s and 7.515 s. All 29 and 16 samples respectively had six tracks. 270 entity observations, zero dialogue openings, largest sample interval 516 ms. | Different map from the earlier test. Six tracks per visit do not prove twelve distinct characters, full coverage or that every track was an NPC. |
| Profile evidence on those two visits | Each had six numeric name references and six known levels. Three tracks moved in each. Primary professions and equipment slots were unknown. | No proof of resolved display names, empty equipment or combat-event coverage. |

Only aggregate observations are reported here. The private visits and generated HTML are deliberately absent. Use the synthetic tests below for repeatable comparisons.

## World Recorder · current state

The widget entry now opens the World Recorder. The legacy notebook below opens only from **Details → Legacy visit plans** and keeps its own files, so existing plans, claims and pending deposits are untouched.

| Evidence | Result | Limit |
| --- | --- | --- |
| Synthetic fixture SYN-WORLD-01 | One recording holds self, hero, henchman, NPC, enemy, spirit, chest and item tracks across a loading break and a map change. The unrelated player never reaches a file. A missing health value stays unknown. Two equal damage events stay two events. | Invented data. |
| Host double for Reforged (SYN-WORLD-REFORGED-01) | Party roles, mercenary heroes, the 300-entry cap (flagged as a risk), a loading break with a map change, a failing source and event binding are handled. No string reaches a session file. | A double built from the declared API, not the live host. |
| Pipeline benchmarks | 2.4 ms per sample for 60 agents and 12 ms for 300 on 32-bit Python 3.13, before host reads. See [benchmarks](benchmarks.md). | Host read time unmeasured. |
| In game, 20 December 2026 | The owner saved two complete recordings, one on an explorable area and one on a festival outpost. Both were read back by `session_report.py` on the owner's computer. | The recordings and their counts stay private. Two defects were reported, see below. The full [field test](field-test-world-recorder.md) is not finished. |
| SYN-PROGRESS-01 | Quest log and mission bitmaps, numbers only, beside each span at start and on change (5 s checks); unknown never empty; failures never stop a recording; consent version 2 for sharing. See [ADR 0007](adr/0007-quest-and-story-progress.md). | Host is faked. Not yet read in game: `log_state` meaning, marker `0, 0`, bitmap decoding and read cost unverified. |
| SYN-SHARE-01, SYN-COLLECT-01 | Opt-in sharing of recordings sealed after consent to a synced folder, verified copies, retry, pause, withdrawal of sent files only; owner collector staging and validating untrusted files, never following links or junctions, counts-only output. Start-up host check names missing required and optional features. See [ADR 0006](adr/0006-shared-folder-contributions.md). | Temporary folders stand in for cloud sync. Not yet tried with Google Drive, OneDrive or Dropbox, or by a tester. |
| SYN-INCOMPLETE-01 to 03, SYN-BUILD-01, SYN-REID-01, SYN-AUDIT-01 | Host reads without the player (once the host has named it), or with no agent at all, are skipped and tracks continue; a long run ends the span as a gap. Population lower bound per model, decor models by `file_id`, unknown decor never zero. Read-only audit tool printing counts only. See [ADR 0005](adr/0005-incomplete-host-reads.md). | Host is faked. Field checks of 2026-12-20 and 21: no empty sample written after SYN-INCOMPLETE-02, likely fragments 8 % then 0 % of tracks instead of 35 %. SYN-INCOMPLETE-03 field-checked once (6 spans, no sample without the player). The Details build line and its reload warning are checked on fake hosts only. |
| SYN-MAPLAYER-01 | Mission map layer: cells from saved recordings and from the recording in progress, rectangle merge, per-recording cache, painter calls (transform, clip, order), toggle and failure states. See [ADR 0004](adr/0004-in-game-map-layer.md). | Py4GW drawing is faked. Owner reported the layer works in game (20 December 2026). Slowest draw and first-read stutter not yet measured. |
| SYN-DECOR-01, SYN-CONTEXT-01, SYN-SEASON-01 | Decor snapshots once per map and recording, never ending a recording on failure. Festival context from the host variant table. Festival observations kept out of the regular baseline. See [ADR 0002](adr/0002-map-decor-and-seasonal-context.md). | Host decor read not yet run in game. Its cost on a crowded outpost is unknown. |

Trace a recording through the source, under [gwwb_world](../tools/py4gw/WorldBuilder/gwwb_world/):

| Step | Where to read | Invariant to preserve |
| --- | --- | --- |
| 1. Enable | `GWWB.py` (process registry `_gwwb_registry`, drops cached `_gwwb_world.*` modules, then `create_app`) → `world_app.WorldApp` | Live source by default inside the host. Simulation is an explicit, remembered choice in `recorder.json`. Nothing records before **Start Recording**. One app per game process: a new copy of `GWWB.py` closes an idle old app or adopts one that records. A copy that was disabled never reopens from a late `update()`. |
| 2. Draw | `world_view.WorldView` | Pure function of the state dict. Unknown is a dash, never 0. No paths in the main view. |
| 2b. Lock | `world_recorder.WorldRecorder._acquire` | The folder lock is taken lazily. While another holder has it the window says **Waiting for the recordings folder** and retries every 2 s. Recovery and recording only run with the lock. |
| 3. Sample | `world_recorder.WorldRecorder.tick` → `world_reforged.ReforgedWorld.capture` | Location checked before and after each sample. Loading, map change, instance reset, clock reversal, a gap over three intervals and a source error each close the span with a reason. Other players are skipped before anything is stored. |
| 4. Identity | `world_book.WorldBook` | Session-unique track ids, never reused. A return after leaving is a new track. Profiles recheck every 30 s or on signal change. |
| 5. Encode | `world_delta.SessionCodec` | Every frame is validated, then decoded back and compared before it is written. |
| 6. Persist | `world_recorder.SessionWriter`, `world_store.SessionJournal` | Bounded queue, one worker, group commit with fsync, hash-chained journal, content-addressed segments and a sealed manifest. A full queue or disk error stops the recording and keeps the verified part as partial. |
| 7. Recover | `world_store.recover` on open | A journal left by a crash becomes a partial session. A journal that cannot be read is renamed `.damaged` and never deleted. |
| 8. Read offline | `world_store.load_session`, [session_report.py](../tools/py4gw/session_report.py), Rust `session` reader | Readers recompute the summary and reject any mismatch. |
| 9. Decor and season | `world_props` (span open → `maps/<sha256>.json` on the worker), `world_clock` (span open → `clock/<sha256>.json`, UTC minute, in-game source only), `world_context` (host variant table → `host/map-variants.json`), [event_calendar.py](../tools/py4gw/event_calendar.py), [population_report.py](../tools/py4gw/population_report.py) | Decor and clock are separate files. The session format is unchanged. The host's map variants decide the place context (ADR 0002). The declared calendar only qualifies the time of a span: only regular maps in baseline time form the regular population (ADR 0003). |
| 10. Coverage in game | `world_app._start_coverage` → `world_coverage.build_local_map` on its own thread | Reads saved files only. Writes `%LOCALAPPDATA%/GWWB/coverage/coverage-map.html` and opens it with the default browser. |

## Trace a visit through the source

Paths in this section start at [WorldBuilder](../tools/py4gw/WorldBuilder/). The Python modules below the entry point live in [gwwb_world](../tools/py4gw/WorldBuilder/gwwb_world/).

| Step | Where to read | Invariant to preserve |
| --- | --- | --- |
| 1. Enable | `GWWB.py` → `__init__.py` → `create` | Host callbacks own the lifecycle. Import, enable and source switching leave recording idle. |
| 2. Choose work | `view.py`, `RecorderView`, `Widget._record`, `board.py` | A job is (map, category, context, slot). A quick action reuses an owned claim or awaits a successful new claim. Moving maps during the wait cancels the start. |
| 3. Sample | `controller.py`, `provider.py`, `rich_reforged.py` | The host thread reads live objects. Rich NPC and enemy visits check location before and after each sample. A loading screen, instance reset or broken clock can interrupt a visit. |
| 4. Resolve identity | `profiles.py`, `reforged_names.py`, `reforged_equipment.py`, `reforged_conditions.py` | Persist local track numbers. A return after lost visibility can create a new track. Profile revisions have a check time and a default 30 s recheck interval plus signal-triggered reads. |
| 5. Associate events | `reforged_events.py`, `agent_events.py`, `dialogue_evidence.py` | Read closed time windows from an available cooperative queue. Bind actors only to stable local tracks. An offered dialogue option is not a recorded choice. |
| 6. Persist | `delta.py`, `writer.py`, `recovery.py`, `segments.py` | Validate before handing encoded data to the worker. A v4 manifest references ordered, content-addressed `.gws` segments. Preserve the manifest and all segments together. |
| 7. Complete or recover | `controller.py`, `board.py`, [visit_backup.py](../tools/py4gw/visit_backup.py) | A partial recording stays local. A failed submission can remain pending. A stale claim must never overwrite a later generation. |
| 8. Replay | `segments.inspect_visit`, `analysis.py`, `coverage.py`, `atlas.py`, `atlas_ui/` | Validate the chain before playback. The HTML embeds a snapshot and needs regeneration after later deposits. Keep optional labels local. |
| 9. Cross-check | [visit.rs](../tools/kit/src/visit.rs) and [deltas.rs](../tools/kit/src/visit/deltas.rs) | Match the Python reader on valid and corrupt fixtures, including old formats. |

### Timing and storage

- `SAMPLE_MS = 500` targets about 2 Hz. A gap over three intervals interrupts the current visit. A timestamp expressed in milliseconds does not imply sampling every millisecond.
- The 16 MiB limit applies to individual encoded objects. Rich visits can rotate segments. The asynchronous writer separately bounds queued work to 32 entries and 16 MiB. A full queue is a continuity failure.
- An earlier synchronous run had a roughly 9.8 s stall. [benchmark_latency.py](../tools/py4gw/benchmark_latency.py) reproduces the effect by injecting a delay before a flush. The original source of the delay was never established. The bounded worker reduces callback exposure. Measure source time, encoding, write time, queue depth and durable lag separately before increasing cadence.
- A trusted shared filesystem can coordinate claims through locks and atomic publication. There is no public submission service. Ordinary asynchronously replicated folders do not provide those guarantees.

## Field runbook

For an already authorized host, see the [widget guide](../tools/py4gw/WorldBuilder/README.md) and [pilot guide](../tools/py4gw/PILOTE.md). The UI is currently French.

1. Enable **GWWB**. Without settings, **Simulation** loads a five-job example. In the local demo board, **Ouvrir mon plan réel** requests a separate Reforged board. A configured Reforged profile may already open directly.
2. On an explicit local switch, an empty destination can receive the eight-job pilot for maps 280 and 430. Existing plans take priority. A corrupt file or nonempty board missing its plan requires investigation. The fallback keeps sharing, optional names and quest selection off when no real profile supplied them.
3. Check **Py4GW Reforged**, the current map and the job status. **Enregistrer les PNJ** or **Enregistrer les ennemis** starts that category after the claim succeeds. The two buttons do not capture both populations together.
4. Finish on the same map with **Terminer et déposer**. Wait for the submission. Use **Atlas hors ligne** to refresh the snapshot. Generate it before closing if session-only name labels matter.

The private root on Windows is `%LOCALAPPDATA%/GWWB`. Settings live in `settings.json`. The local board is under `plans/<source>/`. The per-destination working area is under `visits/<source>/<bucket>/`. Never publish this root. For offline diagnosis, close the widget or work from a stable private copy. From the repository root in PowerShell, run

```powershell
python -I -B tools/py4gw/pilot.py diagnose "$env:LOCALAPPDATA\GWWB"
python -I -B tools/py4gw/pilot.py report "$env:LOCALAPPDATA\GWWB\plans\py4gw-reforged"
```

Check aggregate counts before reading anything else. Preserve the original journal, reservations, keys and segments. Do not repair by deleting them.

## Problems encountered and next checks

| Symptom | Current understanding | Next check |
| --- | --- | --- |
| Host or widget missing | Launch protection warnings and Python environment problems occurred on one Windows setup. A later successful load does not resolve a security warning. | Keep protections enabled. Check vendor provenance, host version, Python architecture and widget discovery separately. No launcher or DLL is certified by this project. |
| Simulation despite valid settings | Legacy notebook: without `settings.json` it always opens the demo board, and **Ouvrir mon plan réel** is not remembered. The pilot machine had no `settings.json`, which fits the symptom; not reproduced in the host. The World Recorder opens the live source by default and remembers an explicit simulation choice. | In the field test, check that no `[SIM]` line shows at step 1. |
| Mode unavailable | `widget-status.json` records a fixed code. Success states include `py4gw-reforged`, `real_manual` and `real_pilot`. Failure codes combine a stage and kind, e.g. `plan_access` or `host_import`. | Check marker freshness. It is best-effort and proves startup only. Inspect `_STAGES` and `create`. Never log raw host exceptions. |
| "Already recording" at game start, fixed by a widget restart | Reported in the field on 20 December 2026. The recordings folder lock was taken when the window opened, and a missing lock was final until a restart. Likely holders: a late `update()` of a disabled copy of `GWWB.py` reopening the app (its old auto-start had no disabled check), or another game process. Not reproduced in the host. | Fixed by the process registry, the disabled guard and a lazy, retried lock (`test_world_app` HostReloadTests). In the field: start the game twice in a row and check for no **Waiting for the recordings folder** line, or that it clears by itself. |
| Plane is not a floor | In a first field recording, observations on one outpost carry several distinct `plane` values. The coverage map draws one scope per plane, so one place shows as several layers. | Map `plane` to pathing `zplane` before reading layers as floors. Until then treat plane as an unexplained host value. |
| Tracks split, population inflated | First audit of 12 owner recordings (20 December 2026): 11 samples with no agent at all while the map was ready, and agents dropping out for a sample. About 717 of 2,055 tracks look like restarts. The population report counted tracks as NPCs. | Incomplete reads are skipped, the report gives a lower bound, and `session_audit.py` measures fragments ([ADR 0005](adr/0005-incomplete-host-reads.md)). Single-agent dropouts still split tracks: offline linking is the next step. Equipment, `casting_skill`, dialogues and quests are still never captured. |
| Coverage page hard to use | Owner feedback: wanted the explored areas on the game map, like a Texmod cartography mod. | Mission map layer through Py4GW's `DXOverlay` ([ADR 0004](adr/0004-in-game-map-layer.md)). Texture replacement rejected: it needs another attached tool. Owner reported it works in game. Draw cost still to be noted from **Details**. |
| Coverage map never shows | Reported in the field. The in-game button only printed a hint to run a script. | The button now builds and opens the page. Check that the browser opens and that a festival map is labelled. |
| Old behavior after updating | Reforged can cache child modules across toggles. `GWWB.py` now removes every cached `_gwwb_world.*` module before loading, only while no app is open. | Test both cold start and an idle toggle on the packaged widget in the host. |
| Silent agents disappear | The earlier group 6 filter required a quest or active dialogue. It now retains eligible non-players and preserves the mixed group. | Read the last-sample counters. Groups 1, 2, 3 and 6 mean ally, neutral, enemy and NPC/miniature. A mixed record alone cannot prove noncombatant status. |
| Names, equipment or conditions missing | A numeric reference can lack a display label. Reviewed equipment layouts disagreed at 19 vs 16 bytes, so the incompatible table is skipped. Separate hand lookups may work. Six indirect conditions need corroborating effect evidence. | Recheck declarations for each host version. Test blindness, burning, disease, cracked armor, dazed and weakness individually. Keep unsupported fields unknown. |
| Empty action window | The host queue may be absent, disabled, saturated or read elsewhere. The adapter only peeks. Events involving unstable or excluded subjects can be lost. | Compare timing and risk flags with an independently annotated authorized test. No observed action does not prove inactivity. |
| Jobs complete but map looks empty | The board counts jobs. The atlas indexes entity coordinates. Neither measures player exploration. | Check selected map, context, category, plane and export time. See [R4](roadmap.md#r4--exploration-mask). |

## Reproduce a defect without the client

From the repository root, run `python -B -m unittest discover -s tests/py4gw -p "test_mode_switch.py"`. Substitute any filename below. Use [the complete checks](brief/verification.md) before publishing.

| Fixture area | Tests under [tests/py4gw](../tests/py4gw/) |
| --- | --- |
| SYN-MODE-SWITCH, plans, late claims | `test_mode_switch.py`, `test_destination.py`, `test_claim_generation.py` |
| SYN-REFORGED-F-v1, identity and silent tracks | `test_rich_reforged.py`, `test_reforged_names.py`, `test_reforged_equipment.py`, `test_reforged_conditions.py` |
| SYN-REFORGED-ZIP-F-01, extracted package through replay | `test_reforged_widget.py`, `test_reforged_events.py`, `test_map_transition.py` |
| Deltas, failures, recovery | `test_delta.py`, `test_writer.py`, `test_recovery.py`, `test_segment_backup.py` |
| Coverage and rendering | `test_coverage.py`, `test_projection.py`, `test_atlas.py`, [browser checks](../tests/ux/) |
