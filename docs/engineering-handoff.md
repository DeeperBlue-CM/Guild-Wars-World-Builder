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
| Simulation despite valid settings | A standalone interpreter saw the real plan while the host opened the demo. Exact cause unresolved. Earlier generic `plan_error` hid multiple failure modes. | Compare the local state marker before and after an idle disable/enable. Reproduce in a temporary profile with missing, malformed and inaccessible files. |
| Mode unavailable | `widget-status.json` records a fixed code. Success states include `py4gw-reforged`, `real_manual` and `real_pilot`. Failure codes combine a stage and kind, e.g. `plan_access` or `host_import`. | Check marker freshness. It is best-effort and proves startup only. Inspect `_STAGES` and `create`. Never log raw host exceptions. |
| Old behavior after updating | Reforged can cache child modules across toggles. The bootstrap refreshes the old rich provider when its group marker is absent. | Test both cold start and an idle toggle on the packaged widget. Avoid assuming every submodule was reloaded. |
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
