# Session datasets · D1 offline extractor

**Schema note, 14 December 2026.** This note implements milestone D1 of the [session dataset proposal](session-datasets.md). Code: [`tools/dataset/`](../tools/dataset/). Tests: [`tests/dataset/`](../tests/dataset/). Input format: [`gwwb-session` v1](world-session.md).

The extractor turns validated world sessions into runs, decision windows, action evidence and outcomes. It is offline, deterministic and uses the standard library only. It imports only the session reader (`world_store.load_session`). The reader modules are loaded under a private package name, so the widget lifecycle, the recorder, the synthetic world and the host are never imported. No game or Py4GW is needed.

## Reproduce

From the repository root, Python 3.13 or 3.14:

```sh
python -B tools/dataset/build.py --syn-run-01              # record SYN-RUN-01 in a temp folder, then build
python -B tools/dataset/syn_run_01.py .local/syn-run-01    # or record the sessions explicitly
python -B tools/dataset/build.py .local/syn-run-01/sessions --out .local/dataset
python -B -m unittest discover -s tests/dataset
```

The output defaults to `.local/dataset`, which is gitignored. The same sessions, routes and salt give byte-identical files. File names, input order, output location, the clock and the Python version (3.13 or 3.14) do not change the bytes. Any invalid input stops the build and nothing is written. This includes a missing or altered segment, a tampered manifest, a duplicate input or a partial session without `--allow-partial`. A build only replaces an earlier dataset folder, never other content.

## SYN-RUN-01

The fixture contains two fictional attempts on the fictional route `SYN-ROUTE-01`. They are recorded through the real `WorldRecorder` with a fake clock. Every value is invented: maps 30 (outpost), 41 and 42 (route), models, skills, quest 7001, positions and timings. Only for this fixture, session identifiers are derived from a fixed label. This keeps regeneration byte-identical.

| Attempt | Content | Expected outcome |
| --- | --- | --- |
| A | Map entry, CP1, CP2, loading transition to map 42, CP3, quest 7001 observed `completed`. Two genuine equal-time damage events at 3,700 ms. | `success`, 14 windows |
| B | Skill 12 activated at 3,400 ms, interrupted at 3,650 ms. A distinct enemy event shares that timestamp. A competing reader drops one event window at 4,500 ms. An enemy with the same model reappears under a new track at 5,500 ms. The event channel is `off` in map 42, where one cast is seen only as a state change. The hero's health is carried, then stale. Maximum energy is never read. A hesitation produces a repeated unchanged frame at 9,500 ms. The demonstrator returns to the outpost with the quest still active. | `abandoned`, 12 windows |

Known counts: 2 runs, 4 spans, 13 tracks, 26 windows and observations, 56 action evidence records (10 observed events, 45 state changes, 1 inferred), 18 outcome records. Eight frames fall outside the runs.

## Files

All files are canonical JSON (sorted keys, no whitespace, ASCII). Times are session-relative milliseconds. No wall-clock time is kept.

| File | Record | Content |
| --- | --- | --- |
| `runs.jsonl` | Run | Salted dataset-local key (`R` + 10 hex), source key (`S1`…), route and group, `fictional`, start evidence (`map_entry` or `first_observation`), start and end criteria, termination, outcome, `complete`, spans, maps, checkpoints reached and missed, discontinuities, party roles at start, collection scope and patterns (interruptions, stationary windows, deaths, recoveries). `build_version` and `difficulty` are `null` (unknown). |
| `spans.jsonl` | Span | Map, start and end, end reason, nominal interval, frame and event counts, capabilities, time origin, units and clock note. Raw instance uptime is not exported, only whether it was present. |
| `tracks.jsonl` | Track | Span-local track, kind, model, role, first and last observation, frames, profile revisions, `first_is_spawn: false`, end (`left_observation` or span or run end) and ambiguous candidates. Never linked across spans. |
| `windows.jsonl` | Window | `(start_ms, end_ms]` between consecutive frames of one chain. Decision time is `start_ms`. Includes the event channel (`observed`, `degraded`, `off`), evidence ids and counts, `empty_interval`, `repeated_observation`, `commands: "not_recorded"`, `future` references and split. |
| `observations.jsonl` | Observation | Inputs at the decision time only (see below). |
| `actions.jsonl` | ActionEvidence | Evidence stage, subject and recipient tracks, event code and type, value, magnitude and unit, field and before or after values, source time `t_ms`, availability time `available_ms`, interval, order within the frame, source and uncertainty. `is_command` is always `false`. |
| `outcomes.jsonl` | Outcome | Run start, objective states, checkpoints reached (first frame inside a fictional region), map transitions, discontinuities, death and recovery from the `dead` flag, termination and the run outcome with its supporting records. |
| `quality.json` | Quality | Per source: status, breaks, unchanged frames and frames outside runs. Also gaps, transitions, late frames, spans with events off, degraded event frames, risk flags, kinds not attempted, unresolved identities, window breaks, missing values by field and reason, and run, window and evidence totals. |
| `splits.json` | — | Groups, merge reasons, counts per split, leakage check summary. |
| `timeline.txt` | — | Human-readable timeline of each run and window. |
| `manifest.json` | — | Extractor version, feature definition and digest, reader format, producer and module digests, route definitions and digests, salt digest, source manifest and segment digests, and the SHA-256, size and record count of every output file. |

## Evidence stages

| Stage | Source | Meaning |
| --- | --- | --- |
| `observed_event` | A queue event in the frame, such as `skill_activated` or `interrupted` | The source reported this event at `t_ms`. Completeness of the queue is not proven. |
| `state_change` | Difference of the local character's state between the two frames: `moving`, `attacking`, `casting`, `casting_skill`, `target`, `knocked_down`, `dead`, position | Something changed between the samples. Exact time and input are unknown. |
| `inferred` | Rule `possible_skill_start`: `casting` rose with no observed activation of that skill by that actor in the window | A hypothesis with its `basis` (state change ids). Never a command. |

User input, keystrokes and chat are never recorded, so no record is a command. An empty window is never a **wait**. `empty_interval` reads `nothing_observed` when the channel was observed, otherwise `channel_unavailable`. Simultaneous events stay separate records in source order. Events of a frame that opens a chain are kept with `window: null`.

## Observation and freshness

An observation belongs to one window. It contains only rows available at or before the decision time:

- **self:** fields, profile and track;
- **target:** when the self state names one;
- **nearby:** every other visible track, with relative position;
- **context:** map, span, run and span time, objective state, checkpoints already reached, event channel, completeness of recent events, kinds not attempted, compass status and risk flags;
- **recent events:** up to 8 events within 5,000 ms, each with its age and availability age.

Every field is `{value, age_ms, missing}`. `missing` is `unobserved`, `stale`, `null_at_source` or `not_applicable`. A value is never replaced by zero.

**Freshness rule.** A *carry* field (positions, health, energy and flags) uses the frame value when it is not null. Otherwise it uses the last non-null value of the same track in the same span when its age is at most 3 × the span's `interval_ms`. Beyond that limit the value is `stale` and becomes `null`. *Instant* fields (`target`, `casting_skill`, `recharge`) come from the decision frame only. `casting_skill` is `not_applicable` while `casting` is `false`.

**Window breaks.** A window chain breaks at every span boundary and whenever the local character is missing or changes track. It also breaks after an interval longer than the freshness limit. It breaks when the targeted track (or the local character) leaves while a new track of the same kind and model appears in the same frame (`target_identity_ambiguous`). Other such pairs are reported as unresolved identities without breaking.

**Future evidence.** `future.evidence` lists later evidence involving the local character up to 2,000 ms after the window. `future.outcomes` lists outcome records inside the window or up to 2,000 ms after it, plus the run outcome. These are references only. They never appear in observations.

## Runs and outcomes

A run starts at the first frame with the local character on a start map. It continues across `loading`, `map_change`, `gap` and `source_error` breaks when the next span opens on a route map within `max_transition_ms`. It stops on the first of:

| Outcome | Observable evidence |
| --- | --- |
| `success` | The objective quest was observed `completed`. The run ends at that frame. |
| `failure` | The last observed local-character state was `dead`, then an exit map or a non-route map was observed. |
| `abandoned` | An exit map was observed while the objective was not completed and the character was not dead. |
| `unknown` | Anything else, including a stop, an unresumed gap, an instance reset or a partial end. A trace end is never a success. |

A run is `complete` when its start was an observed map entry and its outcome is not `unknown`. Frames outside runs are counted in `quality.json` and not exported.

## Split rule

Complete runs are grouped before windows exist. Runs join one group when they share a route group (retries), a source segment digest (copied recordings) or an identical window content digest (near-duplicates). Each group goes whole to `train`, `validation` or `test` (70/15/15) from the salted SHA-256 of its key. Windows inherit their run's split. The build fails if any of these checks fails:

- a window id is duplicated;
- a window's split differs from its run's;
- a route group spans two splits;
- identical window content appears in two splits;
- an input has a negative age or contains a label, outcome or future section;
- evidence was available before the decision;
- a future reference is not after the window.

No normalization is fitted in D1. With one route, SYN-RUN-01 places both attempts in one split. Multi-group behavior is covered by tests.

## Privacy

Exports carry numeric references only: track, model, skill, map and quest numbers. Names, `name_ref`, map names, session identifiers, raw instance uptime, input paths and account-like fields are excluded.

`privacy.py` checks every record before writing. It refuses keys with forbidden tokens (`name`, `account`, `email`, `path`, `file`, `user`, `player`, `session`, `chat`, `ip` and others). It also refuses strings outside a short vocabulary or digest pattern, 32-hex session-like strings, drive or home paths, and local account or machine names.

The same byte-level checks cover every file, including the timeline. The salt digest is stored, the salt is not. Use a private `--salt` when run keys must not be reproducible by others. Rare routes and timings can still identify a person. Sharing a dataset remains opt-in and outside D1.

## Not included

D1 does not include:

- human annotations (`annotation: null`), action labels, inferred destinations or intent;
- user commands, keystrokes or chat;
- dialogue interactions;
- gadget interaction state;
- normalization or features fitted on data;
- any model, policy, simulator or game integration;
- the D2 episode browser.

Identity is never carried across spans or ambiguous reappearances. The cooldown and skill catalogue is not joined. Party composition is limited to roles visible at the run start.
