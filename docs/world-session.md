# World session format · `gwwb-session` version 1

**Specification · 14 December 2026** · [Decision record](adr/0001-unified-world-session.md) · Reference reader: [`world_delta.py`](../tools/py4gw/WorldBuilder/gwwb_world/world_delta.py) · Independent reader: [`session.rs`](../tools/kit/src/session.rs)

A world session is what one **Start Recording … Stop & Save** produces. It records every supported population around the player on one clock, across map changes, without a plan or a reservation. This page is normative for producers and readers. The field tables live in [`world_schema.py`](../tools/py4gw/WorldBuilder/gwwb_world/world_schema.py) and are mirrored in Rust. A change to either requires a new format version.

## Vocabulary

| Term | Meaning |
| --- | --- |
| Session | One recording. A random 32-hex identifier, private to the machine. One clock, `t_ms`, in milliseconds since the start. |
| Span | One continuous observation of one map instance. Opened by a `span` row, closed by a `break` row. Tracks never cross spans. |
| Track | One observed subject inside one span: the local character, an NPC, an enemy, a gadget, an item. Identifiers are unique in the whole session and never reused. |
| Profile | Slowly changing fields (name reference, professions, level, equipment models, skill bar). Stored on first sight, then only as revisions. |
| State | Per-sample fields (position, health, flags). Stored on first sight, then only as changes. |
| Event | A discrete host event (skill, attack, damage, effect) with its own source time. Equal-time events are kept separately and in source order. |

**Semantics that every reader must preserve.** `null` means unknown, never zero, false or absent. `left` means the subject is no longer observed, never death or despawn. A track's first row is its first observation, never its spawn. A `break` means nothing is known in between: no path, no presence, no events. A hole in the frame times inside a span (a host read skipped as incomplete, [ADR 0005](adr/0005-incomplete-host-reads.md)) means the same for that moment: missing data, never an empty world. Track identifiers carry no identity beyond their span. Repeated models or positions do not prove that two tracks are the same subject.

## Files

```text
sessions/<source>/
  journal/<session>.jsonl         write-ahead log while recording (private)
  journal/<sha256>.gws            rotated segments of the open session
  saved/<sha256>.json + .gws      complete sessions
  partial/<sha256>.json + .gws    interrupted or recovered sessions, never shared automatically
```

`<source>` is `synthetic` or `py4gw-reforged`. Every manifest and segment is named `<sha256>.json` or `<sha256>.gws`, the SHA-256 of its exact bytes, and published atomically. Readers refuse any other name. Keep a manifest with all its segments.

### Segment

Canonical JSON (sorted keys, no whitespace, no NaN), at most 16 MiB:

```json
{"format":"gwwb-session","index":0,"rows":[…],"session":"<32 hex>","source":"synthetic","version":1}
```

`index` starts at 0 and increases by one. A segment boundary may fall between any two rows. Decoder state continues across segments.

### Manifest

```json
{"duration_ms":4000,"format":"gwwb-session","producer":"gwwb-world/1",
 "seal":"<sha256 of the canonical manifest without seal>",
 "segments":["<sha256>",…],"session":"<32 hex>","source":"synthetic","status":"complete",
 "summary":{"events":3,"frames":9,"spans":[{"end":"map_change","end_ms":2000,"map_id":7,"span":1,"start_ms":0},…],"tracks":12},
 "version":1}
```

- `status` is `complete` only when the user stopped and every row was durable. Otherwise `partial`.
- `duration_ms` equals the `t_ms` of the last row.
- `summary` is derived. Readers recompute it from the rows and reject the session if it differs. `end` is `null` for a span left open by an interruption (partial only).
- The seal detects accidental edits. It authenticates nobody.

### Journal

Line-oriented, each line `["<sha256(previous digest + json)>",<canonical json>]\n`, starting from an empty digest. The first line is the header `{"format":"gwwb-session","segments":[…],"session":…,"source":…,"version":1}`. Each later line is one row. On rotation the rows written so far become a segment and the journal restarts with a header listing all segments. Recovery keeps the longest verified prefix, writes it as a `partial` session and preserves a damaged original as `.damaged`. A recovered end is always uncertain.

## Rows

Every row is an object with `row` and `t_ms`. Rows are ordered. `t_ms` never decreases. Frames of the same span have strictly increasing `t_ms`.

### `span`

```json
{"row":"span","t_ms":0,"span":1,"map_id":430,"instance_ms":81234,"interval_ms":500,
 "capabilities":{"compass":{"radius":5000.0,"status":"declared"},"events":"peek","kinds":["ally","enemy","gadget","item","minion","neutral","npc_minipet","self","spirit_pet"],"party_roles":true}}
```

- `span` starts at 1 and increases by one. A new span may only open at the start or after the previous span's `break`.
- `map_id` and `instance_ms` (instance uptime from the host) may be `null` when unknown.
- `interval_ms` is the nominal sampling interval. Actual intervals are the differences between frame times.
- `capabilities` states what the producer attempted in this span. A kind missing from `kinds` was not attempted, so its absence from tracks says nothing. `events` is `off`, `peek` (read-only snapshot of a shared host queue) or `cooperative`. `compass.status` is `declared` (a host constant, not verified visibility), `verified` (owner-reviewed evidence) or `null` with `radius: null` when unknown.

### `frame`

```json
{"row":"frame","t_ms":500,"span":1,"instance_ms":81734,
 "new":[{"id":3,"kind":"enemy","model":1234,"profile":{…},"state":{…}}],
 "changes":[{"id":1,"state":{"x":12.5,"hp":0.75}},{"id":2,"profile":{"level":20}},{"id":4,"check":true}],
 "left":[5],
 "events":[…],"interactions":[…],"quests":[…],"risks":{"possibly_full":true}}
```

Only `row`, `t_ms` and `span` are required. Every other key is omitted when empty.

- `instance_ms` is present when the host clock was read for this frame. A decrease within a span is invalid (an instance reset must close the span).
- `new` lists tracks seen for the first time, sorted by `id`. `id` is greater than every identifier used before in the session. `profile` and `state` contain exactly the fields of the kind. `model` is a positive integer or `null`.
- `changes` lists tracks already active, sorted by `id`. `state` holds only fields whose value differs from the previous one. A scalar differs when its JSON type or value differs, so `0`, `0.0`, `-0.0` and `false` are four values. A list (adrenaline, recharge) differs only if some element differs by numeric value: `[0, …]` and `[0.0, …]` are the same list, and so are `-0.0` and `0.0` inside a list. This keeps version 1 readers in agreement; a later version may make lists strict. `profile` holds only changed profile fields and increments the revision. `check: true` records an unchanged profile check. A change with nothing in it is invalid.
- `left` lists active tracks not observed in this frame, sorted. A track that is neither new, changed nor left keeps its previous values.
- `risks` holds only flags whose value changed since the previous frame of the session. All flags start `false` and persist across breaks and spans.
- An unchanged frame is still written: it proves a sample was taken.

### `break`

```json
{"row":"break","t_ms":2000,"span":1,"reason":"map_change"}
```

Closes the open span. Every active track ends with it. `reason` is one of `stop`, `map_change`, `loading`, `instance_reset`, `gap`, `clock`, `source_error`. A complete session has no open span: on **Stop & Save** the recorder closes an open span with `stop`. If the user stops during a loading screen, the last span already ended with `loading`.

## Kinds and fields

| Kind | Source | Notes |
| --- | --- | --- |
| `self` | The local character, from the host's player identity | At most one active. Never another player. |
| `ally` | Allegiance 1, non-player | Heroes, henchmen, mercenaries and allied NPCs. `role` tells them apart only with host party evidence. |
| `neutral` | Allegiance 2 | |
| `enemy` | Allegiance 3 | |
| `spirit_pet` | Allegiance 4 | Spirits and pets. Not separated without further evidence. |
| `minion` | Allegiance 5 | |
| `npc_minipet` | Allegiance 6 | NPCs and miniatures share this group. A silent agent is not proven to be a noncombatant. |
| `gadget` | Gadget array | Chests, doors, shrines and other interactive objects. Interaction state is not yet observed. |
| `item` | Ground item array | Model and position only. No owner. |

Players other than `self` (nonzero login number or player flag) are filtered before any track exists. Their count is not stored.

**Living kinds** (`self` and the six allegiance kinds) share these fields. Units are those of the host and are documented in the [capability matrix](host-capabilities.md).

| Group | Fields |
| --- | --- |
| Profile | `name_ref`, `primary`, `secondary`, `level`, `weapon`, `offhand`, `chest`, `legs`, `head`, `feet`, `hands`, `costume_body`, `costume_head` (positive integers or `null`), `role` (`hero`, `henchman`, `mercenary`, `companion`, `party` or `null`) |
| State, numbers | `x`, `y` (required numbers), `z`, `orientation`, `vx`, `vy`, `hp`, `max_hp`, `hp_regen`, `energy`, `max_energy`, `energy_regen` |
| State, flags | `bleeding`, `crippled`, `poisoned`, `deep_wound`, `conditioned`, `enchanted`, `hexed`, `weapon_spell`, `knocked_down`, `moving`, `attacking`, `casting`, `dead` |
| State, indirect conditions | `burning`, `blindness`, `cracked_armor`, `dazed`, `disease`, `weakness`: `true` only on a positive effect match, otherwise `null` |
| State, references | `plane` (unsigned integer, host value, not a floor number), `owner` (an active track id in the same frame), `allegiance`, `casting_skill` (only while `casting` is `true`) |

**`self` only** adds profile `skillbar` (a list of 8 skill ids or `null` entries, or `null`) and `attributes` (a list of `[attribute_id, base, total]` sorted by id, or `null`), and state `target` (an active track id or `null`), `recharge` (a list of 8 remaining recharge times in milliseconds or `null` entries, or `null`) and `adrenaline` (a list of 8 numbers or `null` entries, or `null`).

**`gadget` and `item`** have an empty profile and state `x`, `y` (required), `z`, `plane`.

## Events, interactions and quests

Rows inside `events`, `interactions` and `quests` reuse the v4 shapes exactly (see [`agent_events.py`](../tools/py4gw/WorldBuilder/gwwb_world/agent_events.py) and [`rich_validation.py`](../tools/py4gw/WorldBuilder/gwwb_world/rich_validation.py)): `{"t_ms","code","actor","recipient","kind","value","unit","magnitude"}`. `actor` and `recipient` are track ids active in the span (including tracks leaving in this frame) or `null`. Event times lie after the previous frame of the span (or at or after the span start for its first frame) and at or before the frame time. They keep source order, including ties. An empty list never proves inactivity. Interaction identifiers increase across the session, while dialogue scope and quest states reset at each break. An offered dialogue choice is never a recorded choice.

Identifiers, counts and times are JSON integers: `1.0` and `true` are not `1`. Readers compare re-encoded rows and summaries as canonical bytes, never with a language's loose equality.

## Decoded frame

Readers expose each frame as the full visible scene, the shared input of the atlas, the exploration mask and the dataset extractor:

```python
{"t_ms": 500, "span": 1, "map_id": 430, "instance_ms": 81734,
 "tracks": [{"id": 1, "kind": "self", "model": 77, "revision": 1, "checked_ms": 0,
             "profile": {...}, "state": {...}}, ...],   # sorted by id
 "left": [5], "events": [...], "interactions": [...], "quests": [...],
 "risks": {"array_full": False, "competing_reader": False, "possibly_full": True, "unsupported": False}}
```

## Validation summary

A reader rejects the whole session, without echoing its content, if any of these fail: canonical bytes and digests, consecutive segment indexes, row order, span sequence, closed field sets per kind, value types, identifier rules, owner and target references, event and interaction ordering, minimal deltas (a change equal to the previous value, an empty change), the derived summary, and `status: complete` with a span left open. A partial session may end inside an open span.
