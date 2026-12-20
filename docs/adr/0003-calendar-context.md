# ADR 0003 · Calendar context beside host map variants

**Status:** accepted by the owner with option D, field review pending · **Date:** 20 December 2026 · **Base:** `e311c5b` (`world-recorder-v1`) · **Related:** [ADR 0001](0001-unified-world-session.md), [ADR 0002](0002-map-decor-and-seasonal-context.md) · **Data:** [event_calendar.json](../../tools/py4gw/event_calendar.json) · **Code:** [event_calendar.py](../../tools/py4gw/event_calendar.py), [world_clock.py](../../tools/py4gw/WorldBuilder/gwwb_world/world_clock.py), [population_report.py](../../tools/py4gw/population_report.py) · **Tests:** SYN-CAL-01 in [test_event_calendar.py](../../tests/py4gw/test_event_calendar.py), SYN-CLOCK-01 and SYN-SEASON-02 in [test_world_clock.py](../../tests/py4gw/test_world_clock.py)

## Context

ADR 0002 takes the seasonal context from the host's variant table: Kamadan 449 against its Wintersday variant 819, for example. It rejects deciding the season from the recording date, for three reasons: sessions carry no wall date, event dates vary by year, and a calendar guess would label regular maps as festive. The variant table remains the strongest evidence. It does not see everything, though.

- **Festival content in regular maps.**
  - Canthan New Year quest givers stand in Sunqua Vale and Plains of Jarin.
  - NPCs look like pirates during Pirate Week.
  - Halloween alters NPC models in Guild versus Guild.
  - These maps keep their regular map id, so ADR 0002 classifies them `regular`, with basis `no_known_variant` or `host_map_variant`.
- **Presence outside the event window.**
  - During Wintersday the Rift Warden arrives one day after the start.
  - Candy Cane Shard collectors, Frozen Accessory Token NPCs and Glob of Frozen Ectoplasm collectors stay until 9 January, a week after the end.
  - Halloween token NPCs stay until 8 November.
  - Whether these NPCs appear on a variant map or a regular map after the end is unverified.
- **Weekly rotations.**
  - Nicholas the Traveler and the weekly bonuses change every Monday at 15:00 UTC.
  - One bonus opens The Deep and Urgoz's Warren from Kaineng Center.

Without a time context, a regular map visited during a festival and the same map visited in January land in one `(base map, regular)` group. A festival NPC then looks like a resident.

## Decision

1. **Host variants stay primary.** ADR 0002 is unchanged. A variant map is `event` whatever the date.
2. **Keep the calendar as declared reference data.**
   - `gwwb-calendar` v1 holds annual windows in UTC, phases (finale, late arrivals, trailing NPCs), area statements, dated per-year overrides, conflicts between sources and gaps.
   - Each value names its source and wiki revision. Its status stays `declared` until owner review.
   - It never labels a map as festive and never proves that an NPC is present. It only qualifies the time of a span.
3. **Attach a calendar context to each span, from its UTC start and end.** There are four kinds:
   - `unknown`: no reliable UTC time. Every existing v1 session is in this case.
   - `boundary`: within the margin (120 minutes, provisional) of any start or end, or a span whose start and end give different keys.
   - `festival`: inside a window or one of its phases.
   - `baseline`: none of the above.

   `week` is the Monday 15:00 UTC that starts the weekly rotation. It is used only for rotating NPCs.
4. **The group key becomes `(base map, host context, calendar context)`.** `boundary` and `unknown` never join `baseline`. For a regular map, only `baseline` spans form the regular reference.
5. **Classify entities conservatively.**
   - A model seen only in festival contexts, or only on variant maps, is an *event candidate*. It keeps its events and phases.
   - It becomes *regular* only once it has been seen in `baseline` spans of a regular map.
   - Trailing phases count as festival.
   - A model never seen in baseline stays unknown, not festival-only.
   - A conflict is reported, never resolved silently. A variant map observed outside every window is one example. A trailing NPC seen on a regular map is another.

6. **The clock file (option D).**
   - When the recorder opens a span, a source that offers a wall clock (`utc_now`, only the in-game Reforged source) gives the computer's UTC time. The recorder writes `<sessions>/<source>/clock/<sha256>.json`, format `gwwb-span-clock` v1, from the disk worker.
   - The file names the source, session id, span number and span time `t_ms`, so it joins the session exactly. `utc` is floored to the minute, as `YYYY-MM-DDTHH:MMZ`.
   - `clock` is `system` (read from the computer clock, not verified), `implausible` (before 28 April 2005 or after 2100) or `error`. Only `system` carries a time; the other two say why the time is unknown.
   - The span end is its start plus the session's own span duration. A failed write is counted in the recorder state and never ends or alters the recording.
   - Offline, a span gets `unknown` when its clock file is missing, not `system`, duplicated with different content, or names another span time. The last two are counted as clock conflicts in the report.
   - Synthetic sources offer no wall clock, so the synthetic datasets stay deterministic and write no clock file.

## Alternatives considered

| Option | Benefit | Cost or risk | Outcome |
| --- | --- | --- | --- |
| A. Host variants only (ADR 0002 as is) | Observed evidence, no upkeep | Blind to festival content in regular maps and to trailing phases | Kept as primary, not sufficient alone |
| B. Store the UTC time of every row | Full recomputation | More personal behaviour in every file, for no gain over the span start | Rejected |
| C. UTC start of each span in a `gwwb-session` v2, context derived offline | Recomputable when the calendar is revised. Minute precision is enough near boundaries | New session version with Python and Rust readers. v1 readers reject a new field by design | Rejected by the owner for now: D gives the same data without a format change |
| D. Side file with the wall-clock start of each span, like the ADR 0002 decor snapshots | No session format change, same private file family | More small files to keep with the session. A missing file means `unknown` | **Chosen** by the owner on 20 December 2026 |
| E. Store only the derived key at capture time | Least personal data | Wrong forever if the calendar was wrong. Cannot be reviewed | Only in shared summaries |
| F. Player tags the festival by hand | No calendar | Unreliable, and blind to phases | Rejected |

## Answers to the ADR 0002 objections

- **No wall date.** C or D adds one per span. Existing sessions stay `unknown`, never guessed.
- **Dates vary by year.** Per-year overrides take precedence, and the boundary margin covers time-zone drift. A new calendar version means re-deriving contexts, never editing sessions.
- **Calendar labels regular maps as festive.** The calendar qualifies time, not places. A regular map in a festival window remains `regular` for the host. Only its observations are kept out of the baseline.

## Impact

- **Recorder.** `world_recorder.py` writes the clock file beside the decor snapshot. `world_reforged.py` offers `utc_now` only when the widget passes it. The session format, its readers and the Rust crates are unchanged.
- **Reports.** `population_report.py` groups by `(base map, host context, calendar key)`. Only a regular map in a `baseline` span joins the regular population. Every recording made before this change, including the Wintersday 2026 ones, is `unknown` and stays out of it. Not done yet: the coverage summary still has no time context. It needs a new `gwwb-coverage` version, and earlier summaries count as `unknown`.
- **Guidance.** "Needs another visit" and the map queue are computed per context. A Wintersday visit never clears a baseline cell, and the reverse is also true.
- **Upkeep.** A reviewed override is added whenever ArenaNet moves or repeats an event.

## Privacy

- The UTC start of a span is personal behaviour. It stays private. Shared outputs carry only the context key and, when needed, the week bucket.
- The calendar holds public facts with their sources. It contains no game assets.

## Known uncertainties

- The system clock may be wrong, and its reliability is unverified. That is why the file records a `clock` status and why the boundary margin exists.
- Times differ between sources:
  - the wiki gives fixed UTC times, while the official site says noon Pacific, which moves with daylight saving;
  - Anniversary starts on 15 April in the wiki template and on 22 April in its event table. The earlier date is kept.
- Coverage is incomplete:
  - phases are documented only for Wintersday and Halloween;
  - area lists are incomplete and carry no map ids;
  - daily Zaishen rotations are not covered.
- No year page for Wintersday 2026 existed at retrieval, so the dates are assumed unchanged.

## Review

The owner chose D on 20 December 2026. The margin, the entity rule and the calendar values stay to be reviewed; the calendar keeps `status: declared` until then.

The current Wintersday runs until 2 January 2027 at 20:00 UTC, with trailing NPCs until 9 January. A field scenario prepared for the owner can check three things during it:
- the variant ids of the decorated outposts;
- the Rift Warden's arrival;
- one regular explorable area with festival NPCs.

Nothing is collected automatically.
