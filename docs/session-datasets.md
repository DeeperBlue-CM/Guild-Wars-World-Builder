# Follow-on project · session datasets and learning from demonstrations

**Design proposal, 14 December 2026. No runtime, trained policy or bot is included.** [Recorder state](engineering-handoff.md) · [Capture prerequisites](roadmap.md)

## Objective

Turn repeated, authorized demonstrations into comparable episodes. A player might complete the same dungeon several times, try a faster route, fail an encounter, recover, or run a chest route with different outcomes. A researcher should be able to ask what was observable at a decision point, what the demonstrator did and what followed.

The long-term use case includes generating and evaluating bot behavior from demonstrations. Start with offline analysis, then evaluate candidate behavior in a controlled simulator. Game integration, unattended execution and any decision to deploy automated behavior are separate from recording and dataset preparation. The recorder must remain usable without a learner.

## Why the existing pilot is insufficient

The v4 recordings establish NPC and enemy observations in separate jobs. They exclude player identities and do not provide a synchronized local player, party, object and action timeline. Aligning files by elapsed time would invent a scene. Historical visits can support replay and population studies. They cannot directly supervise a player's route or decision policy.

Use the proposed unified session from [R1 and R2](roadmap.md#r1--host-capabilities-and-proposed-contract) as the producer boundary. Keep the dataset reader independent of the host. A new exporter must never reinterpret the original recording in place.

## Data flow

```text
Private session + ordered segments
   → integrity and consent checks
   → validated spans, local tracks, state changes and events
   → episodes with quality and provenance
   → analysis tables and frozen train / validation / test splits
   → next-action baseline and simulator evaluation
```

All names below are proposed concepts. No file format or ML library has been selected.

| Record | Minimum information | What to avoid |
| --- | --- | --- |
| Run | Random dataset-local key, activity, build version, difficulty, party composition, start/end criteria, outcome, duration and collection scope | Account identifiers, names, absolute paths and exact personal schedules |
| Span | Map, instance boundary, coordinate units, time origin, clock uncertainty, source capabilities and reason for ending | Interpolating through a loading screen or across a disconnect |
| Track | Span-local subject, role and provenance, model reference, first/last observation, profile revisions | Assuming a persistent identity from a repeated model or position |
| Observation | Relative time, self and party state, target if known, eligible surrounding actors, objects, geometry and field validity | Ground truth that was unavailable to the demonstrator |
| Action evidence | Actor, time, target when known, observed skill or interaction, evidence stage, source and uncertainty | Treating a state change as proof of the user's exact input |
| Outcome | Timestamped observable consequences, objective completion, failure, recovery, timeout or unknown | Assigning success solely because a trace ends |
| Quality | Gaps, late frames, unavailable channels, saturation, clock drift, partial status, unresolved identities | Replacing missing health, intent or cooldown with zero |

### Example decision window

A synthetic actor has a target and a skill begins at 1,200 ms. An interruption is observed at 1,450 ms. The next valid state is at 1,510 ms. The export should preserve the target evidence and both events. A skill-start predictor may use only information available before the start. The interruption is future evidence. The user's exact click time remains unknown. If the event channel was down, an empty interval must not become a labelled **wait** action.

## Build a trustworthy corpus

1. **Define the task first.** For a dungeon, define entry, rooms, checkpoints, wipes, completion and retries. For a chest run, separate approach, interaction, observed reward and departure. Keep abandoned, failed and successful runs.
2. **Preserve provenance.** Bind each derivative to the source digests, reader version, feature definitions, annotation version and sampling policy. Keep the original data private and unchanged. Quarantine broken chains. Summarize exclusion reasons.
3. **Align conservatively.** Keep original event times and order plus an availability time when known. Use only a last confirmed value within a documented freshness limit. Expose age and missingness. Break windows at gaps, ambiguous identity reuse and transitions. Keep simultaneous distinct events.
4. **Separate evidence from labels.** Distinguish an observed cast, a user command, an inferred destination and an outcome. Use explicit evidence for each. Store human annotations separately with confidence and reviewer agreement. Avoid collecting raw keystrokes or chat.
5. **Protect evaluation.** Split complete runs before creating overlapping windows. Group retries, copied segments and near-duplicate routes to prevent leakage. Reserve held-out variations in layouts, builds and party compositions. Fit normalization on training data only.
6. **Keep distribution opt-in.** Sharing map coverage does not authorize sharing trajectories or using them for learning. Keep direct identifiers out. Treat rare routes and timing patterns as potentially identifying. Support withdrawal and regeneration of derived sets.

## Evaluation sequence

| Milestone | Deliverable | Acceptance criterion |
| --- | --- | --- |
| D1 · Offline extractor | Synthetic reader, schema note and quality report | Known fixture counts, exact local time order and repeatable output digests. A missing segment fails validation. No game dependency. |
| D2 · Episode browser | Compare two runs at shared checkpoints, including a failure | Each label links back to a source observation or a documented annotation. Missing information is visible. |
| D3 · Behavior baseline | Compare a simple frequency baseline and a learned next-action model on held-out demonstrations | Report per-action precision/recall, target accuracy when supported, timing error and abstentions. Check future-information leakage and class imbalance. |
| D4 · Simulated evaluation | Replayable scenario suite for a generated behavior policy | Report completion rate, time, invalid actions, recovery and behavior under missing observations. Compare multiple seeds and unseen variations. |

A recorded replay cannot reveal how enemies or objects would have reacted to a different decision. Closed-loop evaluation therefore needs a simulator with explicit rules and limitations. A high next-action score alone does not demonstrate autonomous completion of a dungeon.

## First independent task

Draft **SYN-RUN-01** as two fictional attempts on the same route. One succeeds. One contains an interrupted skill, a missing event window, a map transition and an abandoned objective. Include a repeated observation and two genuine equal-time events. Export a small human-readable example and a test manifest. Require deterministic reconstruction, no cross-split duplicate windows, no invented commands and a privacy check. Use this fixture to review the R1 contract before any large collection effort.
