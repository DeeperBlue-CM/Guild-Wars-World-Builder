# ADR 0001 · Unified world session format

**Status:** accepted for implementation, field review pending · **Date:** 14 December 2026 · **Base:** `3c7c9f8` · **Spec:** [world-session.md](../world-session.md)

## Context

The v4 visit records one category (NPC or enemy) for one planned job `(map, category, context, slot)`. A map change, a loading screen or a gap interrupts the visit and makes it partial. Two populations recorded in separate jobs cannot be combined into one scene without inventing simultaneity. The local character is deliberately excluded, so the player path, compass footprint and decision context needed by the exploration mask (R4) and the session datasets (D1) do not exist.

The owner asked for one **Start Recording** action that captures every supported population around the player until **Stop & Save**, across maps, without understanding reservations.

## Decision

Introduce a new, independent **world session** format (`"format": "gwwb-session", "version": 1`) beside v1–v4 visits.

- A session is a single ordered stream of rows on one session clock. It contains consecutive **spans**. A span is one continuous observation of one map instance. Loading screens, map changes, instance resets, clock gaps and source errors close the current span with an explicit `break` row. The session continues. Nothing is interpolated across a break.
- Every living or object population supported by the host is a **track** with a `kind`. Track identifiers are unique within the session and never reused, so a track of one span can never be confused with a track of another span. The local character is a track of kind `self`, at most one per span. Other players are never recorded.
- Profiles (invariant or slowly changing fields) are stored once per track and then as revisions. States are stored as minimal changes. Events, interactions and quest transitions keep their own source times and order, including equal-time duplicates.
- Storage reuses the proven v4 mechanics: a hash-chained write-ahead journal, content-addressed `.gws` segments under 16 MiB, a sealed manifest and a recovery path that only ever produces `partial` sessions. The number of segments is unbounded, so the 16 MiB object limit does not limit session length.
- The manifest carries a derived `summary` (spans, counts). Every reader recomputes it from the rows and rejects a mismatch.
- Legacy v1–v4 visits, the plan, claims and reservations remain untouched and readable. The legacy notebook stays available behind **Details** until a reviewed migration exists.

## Alternatives considered

| Option | Benefit | Cost or risk | Outcome |
| --- | --- | --- | --- |
| A. Extend v4 with more categories | Reuses readers and the board | v4 is bound to a job and one category. Map changes stay fatal. Old readers would accept files whose meaning they misread. | Rejected |
| B. Several v4 visits started together | No format change | Separate clocks and identities. Alignment by elapsed time invents a scene. Claims multiply. | Rejected |
| C. New session format over the same segment and journal primitives | Clear semantics, multi-map, one clock, independent of claims | New reader in Python and Rust. Atlas needs a new loader. | **Chosen** |
| D. Binary or columnar container (e.g. compressed Arrow-like blocks) | Smaller files | New dependency or custom codec inside the host. Harder review. No measured need yet. | Deferred until benchmarks show JSON deltas are a bottleneck |

## Consequences

- Claims and plans are not required to record. Contribution and coverage sharing are handled later by separate, explicit exports (R5). A session is never uploaded automatically.
- Python and Rust must agree on valid, damaged and truncated fixtures (SYN-WORLD-01 family).
- Recording other players stays forbidden. The `self` channel records only the local character, without its name, account, guild or chat.
- Unknown values remain `null`. A track leaving observation is `left`, never death. First observation is never spawn.
- The sampling interval is a session parameter recorded in each span. The default stays 500 ms until host benchmarks justify a change.

## Privacy review checklist

- No strings from the host in the stream. Names are numeric references only. Optional local labels stay in memory for the session, as in v4.
- No agent handle, login number, player number of another player, account or character name, guild, chat, party member names or file paths.
- The session folder is private (`%LOCALAPPDATA%/GWWB/sessions`). Coverage summaries derived from it are a separate, explicit export.

## Review

Field semantics need owner validation in game (see [the field checklist](../field-test-world-recorder.md)). Format changes after publication require a new version number and cross-reader tests.
