# Py4GW Reforged host · data capability matrix

**Host revision pinned: `apoguita/Py4GW_Reforged` at `df296a9` (2026-12-09).** Static reading only. No game client was run, no host module was imported and no host file was modified. Every reference below is relative to the host repository root (`stubs/…`, `Py4GWCoreLib/…`) or to this repository (`tools/py4gw/…`). Line numbers are valid for that revision only and must be rechecked on every host update.

## How to read this document

Status codes, cumulative from left to right:

| Code | Meaning |
| --- | --- |
| **D** | Declared. A stub (`stubs/*.pyi`) or a Python signature exists. For a native function the implementation lives in the DLL and is **not visible**. |
| **I** | Implemented. The Python logic that produces the value is visible and was read. |
| **U** | Used by the GWWB recorder (`tools/py4gw/WorldBuilder/gwwb_world/`). |
| **O** | Observed in game, and only as stated in [engineering-handoff.md](engineering-handoff.md). |

Other conventions:

- **Unit "declared"** means a stub, docstring or struct comment states it. **"inferred"** means it is deduced from consumers, names or GWCA conventions and needs an in-game check. **"unknown"** means nothing in the tree establishes it.
- **Cost** is a qualitative estimate from the code path. No timing was measured.
- "Struct field" means a ctypes overlay read from live game memory through a pointer (see [F](#f-timing-frame-model-and-thread-safety)). Each attribute access is a raw memory read at access time, not a snapshot.
- Almost every wrapper returns `0`, `0.0`, `""`, `False` or `[]` when the record is missing. **Those sentinels are not values.** GWWB must treat them as unknown.

---

## A. Local player

**Local agent id.** `Player.GetAgentID()` (`Py4GWCoreLib/Player.py:175`, frame-cached) returns `WorldContext.player_controlled_character.agent_id`, or `0` until `Player.IsPlayerLoaded()` (`Player.py:121`) holds. That check requires a ready map, a connected party record, a valid agent and an agent instance uptime above 750 ms (`Player.py:152`). Native alternatives are declared: `PyAgent.get_controlled_character_id()` (`stubs/PyAgent.pyi:78`), `PyAgent.PyAgent.GetControlledCharacterId()` (`:71`) and `PyAgent.get_observing_id()` (`:77`). Their behaviour during loading is unknown.

| Datum | API (file:line) | Type · unit | Refresh · cost | Limits · failure modes | Status | Privacy | Validation left |
| --- | --- | --- | --- | --- | --- | --- | --- |
| X, Y | `Agent.GetAgentByID(id).pos.x/.y` (`Py4GWCoreLib/native_src/context/AgentContext.py:431`, `GamePos` in `native_src/internals/types.py:95`). Wrappers `Agent.GetXY` (`Agent.py:430`, frame-cached) and `Player.GetXY` (`Player.py:205`) | `float` · game units ("gwinch" in host code, `py4gwcorelib_src/map_overlay/projection.py:204`) · declared name, scale inferred | Live struct read · cheap per field, but each `GetAgentByID` call performs two function-level imports (`Agent.py:75`, `AgentArray.py:223`), a cost the host itself flags as dominant (`py4gwcorelib_src/map_overlay/agents.py:175`) | `Agent.GetXY` returns `(0,0)` when missing. **`Player.GetXY` silently returns the last good position on failure** (`Player.py:211-224`), so a stale value looks current | D I U O (NPC tracks moved) | none | Precision of float vs server rounding |
| Z | `agent.z` (`AgentContext.py:415`); `Agent.GetXYZ` (`Agent.py:443`) | `float` · game units · sign convention unknown | Live read · cheap | `0.0` fallback | D I U | none | Sign and reference of Z |
| Plane | `agent.pos.zplane` (`types.py:99`); `Agent.GetZPlane` (`Agent.py:457`) | `uint32` index · matches `PathingMap.zplane` (inferred) | Live read · cheap | `0` fallback is also a valid plane | D I U | none | Plane ids vs pathing planes |
| Heading | `agent.rotation_angle` (`AgentContext.py:422`), plus `rotation_cos/sin` (`:423-424`); `Agent.GetRotationAngle` (`Agent.py:732`) | `float` · **radians from East, −π..π (declared comment)** | Live read · cheap | `0.0` fallback | D I U | none | Orientation of the Y axis |
| Velocity | `agent.velocity.x/.y` (`AgentContext.py:442`); `Agent.GetVelocityXY` (`Agent.py:769`) | `float` · game units per second (inferred) | Live read · cheap | `(0,0)` fallback; no Z velocity | D I U | none | Unit and update rate |
| HP current | `living.hp` (`AgentContext.py:694`); `Agent.GetHealth` (`Agent.py:907`) | `float` · fraction 0..1 (declared for non-party, `Agent.py:15-17`; inferred for self) | Live read | `0.0` fallback equals "dead" in host logic (`Agent.DEAD_HEALTH_EPSILON`, `Agent.py:18`) | D I U | none | Fraction vs absolute for self |
| HP max | `living.max_hp` (`AgentContext.py:695`) | `uint32` · absolute HP (inferred) | Live read | Likely 0 for non-party (inferred) | D I U | none | Populated for which agents |
| HP regen / pips | `living.hp_pips` (`AgentContext.py:692`); `Agent.GetHealthRegen` (`Agent.py:931`); `Agent.GetHealthPips` (`Agent.py:943`, computed by `Utils.calculate_health_pips`) | `float` · raw regen rate, unit unknown; pips derived `int` | Live read; pips Python math | Pips formula not verified | D I U | none | Unit of `hp_pips` |
| Energy current / max / regen / pips | `living.energy`, `max_energy`, `energy_regen` (`AgentContext.py:687-690`); `Agent.GetEnergy/GetMaxEnergy/GetEnergyRegen/GetEnergyPips` (`Agent.py:858-904`) | `float`, `uint32`, `float` · energy likely fraction 0..1 (inferred), max absolute (inferred) | Live read | `0` fallbacks | D I U | none | Fraction vs absolute |
| Overcast | `living.h0128` via `Agent.GetOvercast` (`Agent.py:1538`) | `uint32` read as `float` · unknown | Live read | Field is an unnamed offset (`AgentContext.py:691`) | D I | none | Whole field |
| Adrenaline (per skill) | `PySkillbar.SkillbarSkill.adrenaline_a/_b` (`stubs/PySkillbar.pyi:18-19`); struct `SkillbarSkillStruct` (`native_src/context/WorldContext.py:412-420`) | `int` · unknown scale | Snapshot on `PySkillbar.Skillbar()` construction | `PySkill.Skill.adrenaline_a/_b` are vestigial (`stubs/PySkill.pyi:101-103`) | D | none | Scale (strikes vs internal units) |
| Professions | `living.primary/secondary` (`AgentContext.py:681-682`, `uint8` 0..10 declared); `Agent.GetProfessions` (`Agent.py:783`) | `int` enum `Profession` | Live read | `0` = None and missing alike | D I U | none | — |
| Attributes | `Agent.GetAttributes` (`Agent.py:248`) → `WorldContext.party_attributes` (`WorldContext.py:720`, `:864-900`) | list of `AttributeStruct` (`level_base`, `level`) | Walks a game array per call | **Party members only** | D I | none | Hero/other party members coverage |
| Skillbar (ids) | `PySkillbar.Skillbar().skills[i].id.id` (`stubs/PySkillbar.pyi:26-34`); wrapper `SkillBar.GetSkillbar` (`Py4GWCoreLib/Skillbar.py:29`) | `int` skill ids | **Each wrapper call builds a new native snapshot; `GetSkillbar` builds eight** (`Skillbar.py:110-118`). Construct once and read `.skills` | Slot index 1..8 in wrapper | D I | none | — |
| Recharge | `SkillbarSkill.recharge` (raw, 0 = ready per host consumers, e.g. `routines_src/Checks.py:1067`) and `.get_recharge` (`stubs/PySkillbar.pyi:22`) | `int` · `get_recharge` in ms (inferred from `py4gwcorelib_src/system_settings/skillbar_plus/runtime.py:159` dividing by 1000); raw `recharge` likely a tick timestamp (inferred) | Snapshot | — | D | none | Both units |
| Skill constants | `PySkill.Skill(id)`: `activation`, `aftercast` (`float`), `recharge`, `energy_cost`, `aoe_range` (`stubs/PySkill.pyi:47-99`) | seconds (inferred), game units for range (inferred) | Native lookup per construction | Static catalogue data, not live state | D | none | — |
| Current target | `PyAgent.get_target_id()` (`stubs/PyAgent.pyi:79`) or `PyAgent.PyAgent.GetTargetId()` (`:69`); wrapper `Player.GetTargetID` (`Player.py:229`) | `int` agent id | **The wrapper constructs a full `PyPlayer.PyPlayer()`** (`Player.py:71-79`), which also loads account name, account email and mission/unlock lists (`stubs/PyPlayer.pyi:17-60`). Prefer the module-level native call | `0` = no target | D | **High via the wrapper** (account data in memory) | Behaviour when target despawns |
| Mouse-over, observed agent | `PyPlayer.mouse_over_id`, `observing_id` (`stubs/PyPlayer.pyi:21-22`) | `int` | Same `PyPlayer` cost | — | D | High (same object) | — |
| Equipment (self) | Bag 22 `Bags.EquippedItems` (`enums_src/Item_enums.py:66`) via `PyInventory.get_bag(22)` (`stubs/PyInventory.pyi:203`); per-item `PyItem.PyItem(item_id)` (`stubs/PyItem.pyi:49-108`) | dict rows `{item_id, slot, model_id, quantity}`; item `model_id`, `model_file_id`, `item_type`, `modifiers`, `dye_info` | Native snapshot per call | Item names need async decode (`RequestName`/`IsItemNameReady`, `PyItem.pyi:101-103`) | D | Medium (inventory is account data) | — |
| Effects, buffs | `PyEffects.get_effects(agent_id)` / `get_buffs` (`stubs/PyEffects.pyi:54-55`); wrapper `Effects.GetEffects` (`Py4GWCoreLib/Effect.py:39`) | `EffectType`: `skill_id`, `attribute_level`, `effect_id`, `agent_id` (caster for maintained, `WorldContext.py:127`), `duration` (`float`, seconds inferred), `timestamp`, `time_elapsed`, `time_remaining` (ms inferred) | Native list copy per call; wrapper constructs a `PyEffects` object each call | **Party members only** (docstrings `Effect.py:11-171`; backing array `WorldContext.party_effects_array`, `WorldContext.py:727`) | D I U (NPC path, see B) | none | Units of all time fields |
| Hexes, conditions, enchant flags | `living.effects` bitmask (`AgentContext.py:696`) with properties `is_bleeding`, `is_conditioned`, `is_crippled`, `is_dead`, `is_deep_wounded`, `is_poisoned`, `is_enchanted`, `is_degen_hexed`, `is_hexed`, `is_weapon_spelled` (`AgentContext.py:745-788`) | `bool` | Live read · cheap | `is_crippled` tests `(effects & 0xA) == 0xA` (`AgentContext.py:760`), which overlaps the "conditioned" bit; possible host bug (inferred) | D I U | none | Each bit, especially crippled |
| Casting state | `living.is_casting` (model_state 65/581, `AgentContext.py:880-882`); `living.skill` (`AgentContext.py:714`); `Agent.GetCastingSkillID` (`Agent.py:1156`); `PySkillbar.Skillbar.casting` (`stubs/PySkillbar.pyi:29`) | `bool`, `uint16` skill id | Live read | `model_state` magic numbers are a closed list (`AgentContext.py:866-887`); unlisted states read as "not casting" | D I U | none | Completeness of `model_state` codes |
| Inventory, consumables | `PyInventory.get_bag(bag_id)` (`stubs/PyInventory.pyi:203`); `Inventory.GetModelCount` (`Py4GWCoreLib/Inventory.py:167`); `PyItem.count_item_by_model_id` (`stubs/PyItem.pyi:121`); bag ids `Item_enums.py:43-66` | dicts / `int` | Native snapshot per bag | — | D I | Medium | — |
| Experience, level | `Player.GetExperience` (`Player.py:377`), `Player.GetLevel` (`Player.py:389`), both `max(value, value_dupe)` from `WorldContext` (`WorldContext.py:766-785`); `living.level` for any agent (`AgentContext.py:683`) | `uint32` XP; `uint8`/`uint32` level | Live read | Local character only for XP | D I | Low | — |
| Morale / DP | `Player.GetMorale` (`Player.py:366`) → `WorldContext.morale` (`WorldContext.py:786`); `PyPlayer.party_morale` (`stubs/PyPlayer.pyi:36`); `Party.GetPartyMorale` (`Party.py:224`) | `uint32` · encoding unknown (GWCA-style 100 = neutral, inferred) | Live read | — | D I | none | Encoding |
| Is dead | `living.is_dead` (bit 0x10, `AgentContext.py:762`), `is_dead_by_type_map` (0x08, `:798`); composite `Agent.IsDead` (`Agent.py:1040`) also counts hp ≤ 1/400 and corpse states | `bool` | Live read | Composite can call a missing record dead only if the record exists; missing record returns `False` | D I U | none | — |
| Map, instance, district | See [D](#d-environment) | | | | | | |
| Titles, faction | `Player.GetActiveTitleID` (`Player.py:595`), `Player.GetTitle` (`Player.py:648`), `Player.GetKurzickData/GetLuxonData/GetImperialData/GetBalthazarData` (`Player.py:539-593`) | `int` | Live read | — | D I | Low (account progression) | — |

## B. World entities

### Population lists

All lists come from one shared-memory snapshot published by the DLL and copied once per frame with a seqlock retry (`Py4GWCoreLib/native_src/ShMem/SysShaMem.py:96-146`, registered at `PreUpdate`, priority 0, `:148-159`). Groups are prefiltered natively (`native_src/ShMem/structs/AgentArraySSM.py:54-72`). **Every group is capped at `AGENT_ARRAY_MAX_SIZE = 300` entries** (`native_src/ShMem/structs/constants.py:1`). GWWB already treats ≥ 300 as "possibly full" (`tools/py4gw/WorldBuilder/gwwb_world/provider.py:50`). The native classification rule behind each group is not visible.

| Group | API (file:line) | Allegiance value (`enums_src/GameData_enums.py:119-126`) | Status |
| --- | --- | --- | --- |
| All agents | `AgentArray.GetAgentArray` (`AgentArray.py:15`) | — (includes items and gadgets) | D I U |
| Allies | `GetAllyArray` (`AgentArray.py:33`) | 1 ally / non-attackable | D I U |
| Neutral | `GetNeutralArray` (`:50`) | 2 | D I U |
| Enemies | `GetEnemyArray` (`:66`) | 3 | D I U |
| Spirits and pets | `GetSpiritPetArray` (`:82`) | 4 | D I |
| Minions | `GetMinionArray` (`:99`) | 5 | D I |
| NPCs and minipets | `GetNPCMinipetArray` (`:116`) | 6 (mixed) | D I U O |
| Items on ground | `GetItemArray` (`:133`), `GetOwnedItemArray` (`:150`) | — | D I |
| Gadgets | `GetGadgetArray` (`:168`) | — | D I U |
| Dead allies / enemies | `GetDeadAllyArray` (`:186`), `GetDeadEnemyArray` (`:205`) | — | D I |

Cost: each call imports the shared-memory module and builds a new Python `list[int]` from the 300-slot struct (`AgentArraySSM.py:39-50`). The struct copy itself is paid every frame whether or not GWWB reads it.

### Classification

| Kind | Most reliable signal (file:line) | Secondary signals | Confidence |
| --- | --- | --- | --- |
| Other player | `living.login_number != 0` (`AgentContext.py:706`, "unique number in instance that only works for players"); `Agent.IsPlayer` (`Agent.py:1441`); `agent_model_type == 0x3000` (`AgentContext.py:674`, declared comment) | `Party.GetPlayers` (`Party.py:71`) for own party | D I (GWWB uses the negative: `login_number == 0`, `rich_reforged.py:58-68`) |
| NPC (any) | `login_number == 0` **read from the living record itself** (wrapper `Agent.IsNPC`, `Agent.py:1446`, also returns true when the record is missing; GWWB guards this in `provider.py:225-228`) and `agent_model_type == 0x2000` | NPC model record `Agent.GetNPCModelByID(player_number)` (`Agent.py:1451`) | D I U O |
| Hero | Own party: `PyParty.PyParty().heroes[*].agent_id` (`stubs/PyParty.pyi:82-89`, `Party.GetHeroes`, `Party.py:81`). Any agent: NPC model flag `is_hero` (`npc_flags & 0x20`, `WorldContext.py:541`) via `Agent.GetNPCFlags` (`Agent.py:1471`) | `PyParty.GetAgentHeroID(agent_id)` (`stubs/PyParty.pyi:147`); `HeroInfoStruct` (`WorldContext.py:264`) | Party list D; model flag D I (bit meaning from struct comment, not verified) |
| Mercenary | Hero entry whose `hero_id` is 28..35 (`HeroType.MercenaryHero1..8`, `stubs/PyParty.pyi:43-50`) | — | D. **A mercenary displays another account's character (inferred; `PyNameObfuscator` counts `mercenary_hits`, `stubs/PyNameObfuscator.pyi:93`). Treat its name as player data.** |
| Henchman | Own party: `PyParty.PyParty().henchmen[*].agent_id` (`stubs/PyParty.pyi:91-95`); `WorldContext.henchmen_agent_ids_array` (`WorldContext.py:733`). Any agent: `npc_flags & 0x10` (`WorldContext.py:537`) | — | D (model flag inferred-from-comment) |
| Pet | Allegiance 4 **and not** `is_spawned` (`Agent.IsPet`, `Agent.py:401`) | `PetModelID` enum (`enums_src/Model_enums.py:147`); NPC model `npc_flags == 0xD` (`WorldContext.py:553`); owner pet only: `PyParty.GetPetInfo(owner_agent_id)` (`stubs/PyParty.pyi:97-106`, `:155`) incl. `pet_name` (player-chosen text) | D I |
| Spirit | Allegiance 4 **and** `is_spawned` (`type_map & 0x40000`, `AgentContext.py:858`; `Agent.IsSpirit`, `Agent.py:391`). Enemy spirits sit in the enemy group with `is_spawned` (`map_overlay/agents.py:246-251`) | `SpiritModelID` enum (`Model_enums.py:31`); `npc_flags & 0x4000` (`WorldContext.py:545`); `type_map` comment "0x40000 = spirit" (`AgentContext.py:701`) | D I. Note `is_spawned` is **not** "entered compass": the bit marks summoned creatures (inferred). First seen is not spawn. |
| Minion | Allegiance 5 (`Agent.IsMinion`, `Agent.py:411`); master in `living.owner` (`AgentContext.py:664`, `Agent.GetOwnerID`, `Agent.py:421`) | `npc_flags & 0x100` (`WorldContext.py:549`); counts per owner `Player.GetControlledMinions` (`Player.py:497`) | D I. Enemy minions presumably stay allegiance 3 (inferred). |
| Minipet | **No declared flag.** Host heuristic: group 6 and `level <= 1` (`py4gwcorelib_src/map_overlay/agents.py:282`) | Item type `Minipet = 34` applies to the inventory item, not the agent (`Item_enums.py:119`) | Heuristic only. GWWB keeps group 6 mixed and flags `minipet_ambiguous` (`rich_reforged.py:209-212`). |
| Boss | `living.has_boss_glow` (`type_map & 0x400`, `AgentContext.py:844`) | `type_map` comment "0xC00 = boss" (`AgentContext.py:701`) | D I |
| Quest giver | `living.has_quest` (`type_map & 0x2`, `AgentContext.py:794`) | — | D I |

### Per-entity fields

| Datum | API (file:line) | Type · unit | Limits · failure modes | Status | Privacy |
| --- | --- | --- | --- | --- | --- |
| Model id | NPC: `living.player_number` ("player number / modelnumber", `AgentContext.py:673`); `Agent.GetModelID` returns that field (`Agent.py:343-348`). Gadget: `gadget.gadget_id` (`AgentContext.py:1040`); `Agent.GetGadgetID` (`Agent.py:1606`). Ground item: `item.item_id` (`AgentContext.py:1008`) then `PyItem.model_id` | `uint16` / `uint32` | For players the same field is a player number, not a model | D I U | Low |
| NPC model record | `WorldContext.npc_models` (`WorldContext.py:804`, struct `:515-531`): `model_file_id`, `npc_flags`, `primary`, `default_level`, `scale`, `sex`, encoded name pointer | ints | Lookup by index then by `model_file_id` (`Agent.py:1461-1467`), so a miss is ambiguous | D I | none |
| Ownership | `living.owner` (`AgentContext.py:664`); item agent `owner` (`AgentContext.py:1007`, `Agent.GetItemAgentOwnerID` returns **999** when missing, `Agent.py:1575`) | agent id | 999 sentinel | D I U | Low |
| Encoded name | `PyAgent.get_agent_enc_name(id)` (`stubs/PyAgent.pyi:98-101`); `Agent.GetEncNameByID` (`Agent.py:161`) | UTF-16LE bytes as `list[int]` incl. terminator | Empty list when absent | D I U O (numeric refs) | **Player names are inline ASCII after prefix 0x0BA9** (`native_src/internals/string_table.py:4,920-929`). GWWB rejects that prefix (`reforged_names.py:54`) |
| Decoded name | `Agent.GetNameByID` (`Agent.py:147`) → `string_table.decode` (`string_table.py:911`) | `str` | **Asynchronous:** returns `""` until a single-worker thread pool (`string_table.py:212`) has decoded it. The first call enqueues a full string-table load from GW.dat on the game thread (`string_table.py:761-784`, about 100K entries per language per the module doc). `IsNameReady` is just "non-empty" (`Agent.py:157`). Player names decode immediately | D I (GWWB uses a private helper `_decode_codepoints_segment`, `reforged_names.py:105`) | **High** for players, guild-related text |
| Level | `living.level` (`AgentContext.py:683`); `Agent.GetLevel` (`Agent.py:846`) | `uint8` | `0` fallback | D I U O | none |
| Professions | `living.primary/secondary` (`AgentContext.py:681-682`); NPC model `primary` (`WorldContext.py:523`) | `uint8` | Handoff: NPC primary professions were **unknown** in the observed visits | D I U (O as unknown) | none |
| Team | `living.team_id` (0 none, 1 blue, 2 red, 3 yellow, `AgentContext.py:684`) | `uint8` | PvP only (inferred) | D I | none |
| Guild | `living.tags.guild_id` (`AgentContext.py:297-302`); `Agent.GetGuildID` (`Agent.py:677`) | `uint16` | Pointer may be null | D I | **Medium** (links players to guilds) |
| Alive / dead | `is_dead` (`AgentContext.py:762`), `is_dead_by_type_map` (`:798`), `is_used_corpse` (`:754`), `is_exploitable` (`:803`), `hp`; composites `Agent.IsDead` (`Agent.py:1040`), `Agent.IsAlive` (`Agent.py:1083`) | `bool` | **Absence from the list is not death.** Dead-group lists exist (`AgentArray.py:186-205`) | D I U | none |
| Spawned | `is_spawned` (`AgentContext.py:858`) | `bool` | Summon marker, not a visibility event (inferred) | D I | none |
| Combat posture | `is_attacking` (model_state 96/1088/1120), `is_moving` (12/76/204), `is_knocked_down` (1104), `is_idle` (64/68/100) (`AgentContext.py:866-887`); `is_in_combat_stance` (`type_map & 1`, `:790`) | `bool` | Closed list of magic numbers | D I U | none |
| Casting skill | `living.skill` (`AgentContext.py:714`) | `uint16` skill id, 0 = none | — | D I U | none |
| Weapon | `weapon_type` (`AgentContext.py:713`, enum `Weapon`, `GameData_enums.py:197`), `weapon_item_type`, `offhand_item_type`, `weapon_item_id`, `offhand_item_id` (`:716-719`); `Agent.GetWeaponType`, `GetWeaponExtraData` (`Agent.py:1296`, `:1326`) | ints | Item ids resolve through `PyItem`, whose `item_id` echoes the argument even on failure (GWWB note, `reforged_equipment.py:88`) | D I U | none |
| Equipment table | `living.equipment` (`AgentContext.py:723-729`, `EquipmentStruct` `:217`) | struct | **Declared `ItemDataStruct.type` is `c_uint32` (`AgentContext.py:63`) giving 19 instead of 16 bytes**; GWWB skips the indexed table (`reforged_equipment.py:21-49`, `tools/py4gw/check_reforged.py:116-138`). Handoff: slots were unknown in game | D I U (O as unknown) | none |
| Effects of arbitrary agents | **Not available.** Only the `effects` bitmask (above) and `visible_effects` (`AgentContext.py:739-743`, `VisibleEffectStruct` id/has_ended `:325-340`) | | `visible_effects` walks an unbounded linked list on each access (GWWB note, `reforged_conditions.py:42`). `PyEffects` covers the party only | D I | none |
| Per-agent energy/health table | `WorldContext.map_agents` (`WorldContext.py:850`, struct `MapAgentStruct` `:30-43`: `cur_energy`, `max_energy`, `energy_regen`, `cur_health`, `max_health`, `health_regen`, `effects`, `skill_timestamp`) | floats | Indexing and coverage unknown | D | none |

## C. Combat and actions

### Native capture: `PyAgentEvents`

| Aspect | Finding (file:line) | Confidence |
| --- | --- | --- |
| Activation | Named listener `"agent_events"`, **enabled by default at startup** (`stubs/PyAgentEvents.pyi:5-7`, `stubs/PyListeners.pyi:11`). Toggle with `PyAgentEvents.enable()/disable()` (`PyAgentEvents.pyi:78-84`) or `PyListeners.enable/disable(name)` (`PyListeners.pyi:35-41`). `disable()` **clears the buffer** | Declared |
| Read modes | `get_and_clear_events()` drains (`:87-89`, "call each frame"); `peek_events()` copies without clearing (`:91-93`, "for debugging"); `get_event_count()`, `get_capacity()` (`:95-96`) | Declared |
| Buffer | Described as a ring buffer (`PyListeners.pyi:11`). Overflow policy (drop oldest or newest) is **not declared**. GWWB assumes capacity 1000 (`agent_events.py:10`); the runtime value is only available via `get_capacity()` | Inferred |
| Record | `PyRawAgentEvent`: `timestamp` (`System::GetTickCount64()` at capture, `:61`), `event_type`, `agent_id`, `value`, `target_id`, `float_value`; `as_tuple()` (`:53-76`). The four `*_max_*` fields are **always 0** (`:56-58`) | Declared |
| Ordering | No sequence number, no loss counter. Capture order presumably equals buffer order (inferred). GWWB rejects windows whose timestamps go backwards (`reforged_events.py:148-154`) | Inferred |
| Competing readers | Any script calling `get_and_clear_events()` or `disable()` removes events for everyone. The host demo has a "Drain" action (`Sources/ApoSource/py4gw_demo_src/combatevents_demo.py:160-164`) | Implemented |
| Cost | `peek_events()` materialises every buffered record as a Python object per call: O(buffer) | Inferred |
| Scope | Which agents produce events (all streamed agents vs party) is **unknown** | Unknown |

Event types and field roles. Declared in `stubs/PyAgentEvents.pyi:19-51`; roles and units from `Py4GWCoreLib/enums_src/Event_enums.py:4-54` and its descriptor table.

| Code | Name | agent / value / target / float | Unit of float |
| --- | --- | --- | --- |
| 1, 2, 7 | SKILL_ACTIVATED, ATTACK_SKILL_ACTIVATED, INSTANT_SKILL_ACTIVATED | caster / skill id / target / — | — |
| 3, 8 | SKILL_STOPPED, ATTACK_SKILL_STOPPED | caster / skill id | — |
| 4, 5 | SKILL_FINISHED, ATTACK_SKILL_FINISHED | caster / skill id | — |
| 6 | INTERRUPTED | interrupted agent / skill id | — |
| 13, 14, 15 | ATTACK_STARTED, ATTACK_STOPPED, MELEE_ATTACK_FINISHED | attacker / — / target (13 only) | — |
| 16 | DISABLED | agent / 1 disabled, 0 can act | — |
| 17 | KNOCKED_DOWN | agent | seconds (declared comment) |
| 18 | CASTTIME | caster | seconds (declared comment) |
| 30, 31, 32 | DAMAGE, CRITICAL, ARMOR_IGNORING | **agent = recipient, target = source** / skill id | fraction of max HP (declared comment); 32 can be negative |
| 33 | HEALING | recipient / skill id / source | fraction |
| 34–38 | CURRENT_HEALTH, CURRENT_ENERGY, HEALTH_REGEN_CHANGE, ENERGY_REGEN_CHANGE, REACHED_MAXHP | declared in the stub only | **absent from the Python `EventType` enum**, so host helpers cannot name them |
| 40, 41 | EFFECT_APPLIED, EFFECT_REMOVED | affected / effect id (visual EffectID namespace) | — |
| 42 | EFFECT_ON_TARGET | caster / effect id / target | — |
| 43 | EFFECT_RENEWED | affected / effect id | GWWB found no producer (`agent_events.py:11`) |
| 50, 51 | ENERGY_GAINED, ENERGY_SPENT | agent | amount / fraction |
| 60 | SKILL_DAMAGE | recipient / skill id | — |
| 70 | SKILL_ACTIVATE_PACKET | caster / skill id | — |
| 80, 81 | SKILL_RECHARGE, SKILL_RECHARGED | agent / skill id | ms (80, declared comment) |

**There is no death, spawn or despawn event.** Death must be derived from polled flags.

### Python layers above the queue

| Layer | Finding | Consequence |
| --- | --- | --- |
| `Py4GWCoreLib/CombatEvents.py` `CombatEventQueue` | `_ensure_init` calls `PyCombatEvents.GetCombatEventQueue()` (`CombatEvents.py:30`), a legacy module that is not imported and, per the host demo, has no live implementation (`combatevents_demo.py:4-6`) | Any call raises `NameError`. Do not use |
| `CombatEvents` helpers | `Enable()` sets the helper callback inactive "by design" (`CombatEvents.py:228-230`); every helper returns empty when inactive (`CombatEventQueue_src/helpers.py:24-33`). Internal history is a `deque(maxlen=2000)` (`helpers.py:17`) | `GetRecentDamage`, `OnDamage` etc. never fire |
| `Agent` combat helpers | `GetTarget`, `GetCastingTarget`, `GetRemainingCastTime`, `GetRemainingRechargeTime`, `IsTargeted`, `GetAgetsTargeting`, `IsSkillOnCooldown`, `GetSkillsOnCooldown`, `GetRecentHealing*`, `HasEffectRenewed`, `GetObservedSkillbar`, `GetAttackTarget`, `HasStance`, `GetStanceID`, `GetKnockDownTimeRemaining` return constants (`Agent.py:978-980`, `:1115-1280`); `CanAct` is always `True` (`Agent.py:958`) | **A constant `0`, `False` or `[]` here is not an observation** |

### Callbacks without polling

| API | What it gives | Status |
| --- | --- | --- |
| `PyCallback.PyCallback.Register(name, phase, fn, priority, context)` (`stubs/PyCallback.pyi:40-47`) | Per-frame scheduling only, not game events. Keyword labels of the first three arguments are mis-ordered in the binding; call positionally (`:34-38`) | D |
| `PyListeners` (`stubs/PyListeners.pyi:9-27`) | On/off switches for native hooks (merchant capture, agent events and convenience automations). **Several listeners act on the game** (`auto_return_on_defeat`, `cinematic_skip`, `auto_open_locked_chest`, `skip_campaign_prompt`). GWWB must never enable them | D |
| `PyDialog` event logs and callback journal (`stubs/PyDialog.pyi:52-79`, `:118-147`) | Discrete dialog send/receive records with `tick`, `agent_id`, `map_id`, `model_id`, `npc_uid`, `event_type`, `text` | D (not used) |
| `PyWorldRender.register_draw` (`stubs/PyWorldRender.pyi:13`) | Render-pass callback for drawing, not data | D |

## D. Environment

| Datum | API (file:line) | Type · unit | Refresh · cost | Limits · failure modes | Status | Validation left |
| --- | --- | --- | --- | --- | --- | --- |
| Map ready | `Map.IsMapReady` (`Map.py:109`, frame-cached; data loaded, not observing, not loading) | `bool` | Several context checks | — | D I U O | — |
| Map id | `Map.GetMapID` (`Map.py:120`, `CharContext.current_map_id`); `PyMap.get_map_id` (`stubs/PyMap.pyi:37`) | `int` | Frame-cached | `0` while not ready | D I U O | — |
| Map name | `Map.GetMapName` (`Map.py:142`, host catalogue) | `str` | Python lookup | "Unknown Map ID" sentinel (GWWB filters, `provider.py:105-107`) | D I U | — |
| Instance type | `Map.GetInstanceType` (`Map.py:53`): 0 outpost, 1 explorable, 2 loading (`enums_src/Map_enums.py:6-9`); `IsOutpost`, `IsExplorable`, `IsMapLoading` (`Map.py:72-97`) | `int` | Frame-cached | Unknown values coerced to Loading | D I | — |
| Region, district, language | `Map.GetRegion` (`Map.py:261`, 255 = invalid), `Map.GetDistrict` (`:289`, −1 = invalid), `Map.GetLanguage` (`:296`) | `(int, str)` / `int` | Frame-cached | — | D I | — |
| Campaign, continent, region type | `Map.GetCampaign` (`:411`), `Map.GetContinent` (`:426`), `Map.GetRegionType` (`:274`) | `(int, str)` | Frame-cached | 255 / 20 sentinels | D I | — |
| Instance time | `Map.GetInstanceUptime` (`Map.py:253`, `AccAgentContext.instance_timer`, `native_src/context/AccAgentContext.py:94`); `PyMap.get_instance_time` (`stubs/PyMap.pyi:43`) | `int` · ms (inferred) | Live read; **not** frame-cached | `0` when context missing | D I U O | Unit, reset on instance change |
| Players in instance | `Map.GetAmountOfPlayersInInstance` (`Map.py:320`); `PyAgent.get_amount_of_players_in_instance` (`stubs/PyAgent.pyi:80`) | `int` | — | Aggregate only | D I | — |
| Vanquish progress | `Map.GetFoesKilled/GetFoesToKill` (`Map.py:369-391`, `WorldContext.py:809-810`) | `int` | Live read | — | D I | — |
| Cinematic | `Map.IsInCinematic` (`Map.py:401`, `CinematicContext.h0004 != 0`) | `bool` | — | Unnamed field | D I | — |
| Map bounds | `Map.GetMapBoundaries` (`Map.py:734`, `MapContextStruct.start_pos/end_pos`, `native_src/context/MapContext.py:750-751`) | 4 floats · game units (inferred) | Live read | Zeros when missing | D I | Meaning of start/end |
| World-map bounds | `Map.GetMapWorldMapBounds` (`Map.py:714`, icon start/end) | 4 floats · world-map units | — | Falls back to "dupe" fields | D I | — |
| Live pathing | `Map.Pathing.GetPathingMaps()` (`Map.py:2102`) → `MapContext.GetPathingMaps` (`MapContext.py:935`); raw structs `GetPathingMapsRaw` | `PathingMap` per plane (`MapContext.py:364-394`): `zplane`, trapezoids (`PathingTrapezoid` `id`, `XTL`, `XTR`, `YT`, `XBL`, `XBR`, `YB`, `portal_left/right`, `neighbor_ids`, `:26-38`), sink/X/Y BSP nodes, portals (`left_layer_id`, `right_layer_id`, `pair_index`) | **Full snapshot walk, cached per map id** | Returns `[]` unless instance type is 0 or 1 (`MapContext.py:946`) | D I | Units and Y orientation |
| Offline pathing | `Map.Pathing.GetPathingMaps(map_id)` → `FfnaMapMethods.GetPathingMapsForMap` (`native_src/methods/FfnaMapMethods.py:93`), reading FFNA chunks from GW.dat through `PyDatReader.read_file_by_id` (`:83-90`; `stubs/PyDatReader.pyi:1-11`, "game-thread" access) | same as live | Synchronous read and parse, cached | Only maps in the internal id table (`GetAvailableMapIds`, `Map.py:2146`) | D I | Thread safety off the game thread |
| Spawn points | `Map.Pathing.GetSpawns` (`Map.py:2152`; `SpawnPoint` x, y, angle radians, FourCC tag, `MapContext.py:253-271`) | floats | Live or offline | Tag semantics partly inferred by the host | D I | — |
| Travel portals | `Map.Pathing.GetTravelPortals` (`Map.py:2161`; `TravelPortal` x, y, z, `model_file_id`, `MapContext.py:818-823`) | floats | Walks all props | Only three hard-coded portal model ids (`MapContext.py:826-830`) | D I | Coverage |
| Props, collision | `PyMap.GetProps()` (`stubs/PyMap.pyi:82`, id, x, y, z, is_interactive, rec_count); `PyMap.GetPropGeometry(prop_id)` (`:89`, 3x4 matrix + local triangles); `BlockingPropStruct` pos/radius (`MapContext.py:639-646`) | floats | Heavy (triangle lists) | "For overlay debugging" | D | — |
| Terrain queries | `PyMap.query_altitude` (`:35`), `RayCast` (`:54`), `RayCastTerrain` (`:63`, fraction 0..1, not world units), `RayCastInteractive` (`:71`) | tuples | Native call per query | — | D | — |
| Path planning | `PyPathing.PathPlanner` (`stubs/PyPathing.pyi:19-64`: `plan` on the game thread, `compute_immediate` synchronous); Python `AutoPathing`/`NavMesh` (`Py4GWCoreLib/Pathing.py:141`, `:665`) | `(x, y, z)` lists | Planner, not recording | `NavMesh` persists with `pickle` (`Pathing.py:398-431`); never load such files | D I | — |
| Gadgets | `GetGadgetArray` + `gadget_id`, `extra_type`, unnamed `h00C4/h00C8/h00D4` (`AgentContext.py:1034-1042`); chest ids in `GadgetModelID` (`Model_enums.py:15`) | ints | Live read | **No open/closed or door state is exposed** | D I U | Meaning of unnamed fields |
| Items on ground | `GetItemArray` + `item_id`, `owner`, `extra_type` (`AgentContext.py:1004-1011`) | ints | Live read | — | D I | — |
| Compass and ranges | `Range` (`enums_src/GameData_enums.py:5-15`): Touch 144, Adjacent 166, Nearby 252, Area 322, **Earshot 1012**, **Spellcast 1248**, Longbow 1498, Spirit 2500, SafeCompass 4800 ("made up"), **Compass 5000** | `float` game units | Constants | Host UI constants. The **actual agent streaming radius is not declared anywhere**; the compass overlay uses `Range.Compass` (`map_overlay/host.py:118`) and a user culling slider of 4000–5000 (`map_overlay/config_ui.py:77`) | D | Real visibility radius |
| Aggro bubble | No constant found. Earshot is the usual proxy (inferred) | — | — | — | — | Whole datum |
| Minimap / mission map | `Map.MiniMap` (`Map.py:1406`), `Map.MissionMap` (`Map.py:891`), `Map.WorldMap` (`Map.py:1853`): frame ids, zoom, pan and projections | UI geometry | Needs the UI frame present | UI state, not world data | D I | — |
| Mission-map icons | `WorldContext.mission_map_icons` (`WorldContext.py:1153`; `MissionMapIconStruct` index, X, Y, option/colour, model_id, `:476-486`) | floats | Array walk | — | D | Coordinate space |

## E. Context

| Datum | API (file:line) | Type | Refresh · cost | Limits | Status | Privacy |
| --- | --- | --- | --- | --- | --- | --- |
| Active quest | `Quest.GetActiveQuest` (`Py4GWCoreLib/Quest.py:9`) → `PyQuest.get_active_quest_id` (`stubs/PyQuest.pyi:36`) | `int` | Constructs `PyQuest` each call | `0` = none | D I U | none |
| Quest completed / primary | `Quest.IsQuestCompleted` (`Quest.py:38`), `IsQuestPrimary` (`:48`) | `bool` | Native | `False` for unknown quest ids too | D I U | none |
| Quest log (recorded since ADR 0007, numbers only) | `PyQuest.PyQuest.get_quest_log()` / `get_quest_data(id)` (`PyQuest.pyi:51-57`); `QuestData` fields incl. `log_state`, `map_from`, `map_to`, `marker_x`, `marker_y` (`PyQuest.pyi:9-25`) | list | Native snapshot | Text fields need the async request/ready/get trio (`:60-105`) | D | none |
| Quest markers | `QuestData.marker_x/marker_y`; `request_quest_info(id, update_markers)` (`PyQuest.pyi:60`) | floats · game units (inferred) | — | — | D | none |
| Mission objectives | `WorldContext.mission_objectives` (`WorldContext.py:978`; `objective_id`, encoded string, `type`, `:226-231`) | ints + encoded text | Array walk + decode | No Python facade | D | none |
| Active dialog | `Dialog.get_active_dialog` (`Py4GWCoreLib/Dialog.py:152`) → `PyDialog.get_active_dialog` (`stubs/PyDialog.pyi:92`; `dialog_id`, `context_dialog_id`, `agent_id`, `dialog_id_authoritative`, `message`, `:24-29`) | object | Native | Returns `None` when all ids are zero (`Dialog.py:156-163`) | D I U O (openings) | Message text is game content |
| Dialog buttons | `Dialog.get_active_dialog_buttons` (`Dialog.py:165`); native buttons `dialog_id`, `button_icon`, `message`, `message_decoded`, `message_decode_pending` (`PyDialog.pyi:34-39`) | list | Native, falls back to parsing inline `<a=…>` tags (`Dialog.py:170-173`) | Offered is not chosen | D I U | — |
| Last selected dialog | `PyDialog.get_last_selected_dialog_id` (`PyDialog.pyi:90`) | `int` | — | Might reflect the local player's own selection (inferred) | D | none |
| Cinematic | `Map.IsInCinematic` (`Map.py:401`), `PyMap.get_is_in_cinematic` (`PyMap.pyi:47`) | `bool` | — | — | D I | none |
| Title / faction progress | See [A](#a-local-player) | | | | | |
| Hard mode | `Party.IsHardMode` (`Party.py:121`) | `bool` | `PyParty` snapshot | — | D I | none |
| Score (PvP), objectives progress | Not found | — | — | — | — | — |

## F. Timing, frame model and thread safety

| Clock | API (file:line) | Unit | Monotonicity | Notes |
| --- | --- | --- | --- | --- |
| Host tick | `PySystem.get_tick_count64()` (`stubs/PySystem.pyi:39-41`, "frame timestamp tick count") | ms (inferred; host helpers call it "milliseconds", `CombatEventQueue_src/helpers.py:12-14`) | Presumably monotonic per process (inferred). "Frame timestamp" suggests one value per frame (inferred) | Same clock as `PyRawAgentEvent.timestamp` (declared, `PyAgentEvents.pyi:61`) |
| Instance time | `Map.GetInstanceUptime` (`Map.py:253`), `PyMap.get_instance_time` (`PyMap.pyi:43`) | ms (inferred) | Resets per instance (inferred) | GWWB uses it for continuity |
| Agent timer | `agent.timer` (`AgentContext.py:410`, "in Frames") | frames | — | `Agent.GetInstanceUptime` converts it with the **FPS limit, not the real frame rate** (`Agent.py:286-299`), so its ms value is approximate |
| Camera timers | `PyCamera.time_in_the_map`, `time_in_the_district` (`stubs/PyCamera.pyi:31-32`) | unknown | unknown | — |
| Dialog log tick | `DialogEventLog.tick`, `DialogCallbackJournalEntry.tick` (`PyDialog.pyi:53`, `:65`) | unknown | unknown | — |
| Profiler | `PyProfiler.get_reports()` (`stubs/PyProfiler.pyi:20`), `start/end(name)` | ms (declared) | — | Usable to measure GWWB's own sample cost |

**Frame model.**

- Widgets are discovered by folder and their `update`, `draw` and `main` functions are registered as per-frame callbacks in `Phase.Update`, priority 99, in contexts `Update`, `Draw` and `Main` respectively (`py4gwcorelib_src/WidgetManager.py:518-545`). The host guidance says `update()` is the non-UI per-frame entry point and `draw()`/`main()` are UI callbacks; none is a startup hook (`docs/py4gw-ai/runtime-conventions.md:9`).
- Data freshness is driven by `PreUpdate` callbacks: shared-memory copy (priority 0), map context pointer (priority 1), agent pointer cache reset (priority 6) and the frame cache reset (priority 7) (`SysShaMem.py:148-159`, `MapContext.py` `enable`, `AgentContext.py:1444-1452`, `py4gwcorelib_src/FrameCache.py:102-113`). **Most of these are registered in the `Draw` context** (explicitly, or as the stub default `Context.Draw`, `PyCallback.pyi:46`). Whether a widget's `update()` (context `Update`) runs after the `Draw`-context `PreUpdate` of the same frame is not declared. A sample taken in `update()` may see the previous frame's lists (inferred).
- `Agent.GetAgentByID` resolves a raw pointer from the shared-memory snapshot and casts it to a ctypes struct (`AgentContext.py:1477-1498`). Fields are read from live memory at access time. If an agent is freed between the snapshot and the read, the read is undefined (inferred). GWWB's double-read checks (`reforged_equipment.py:126-137`, `reforged_names.py`) reduce but cannot exclude torn reads.
- `PyGameThread.is_in_game_thread()` and `enqueue(fn)` exist (`stubs/PyGameThread.pyi:9-16`). Which thread runs each callback context is not declared. String-table loading must run on the game thread (`string_table.py:736-741`); `PyDatReader` describes itself as game-thread access.
- Host per-frame guidance on cost is sparse. The map overlay notes that per-call imports in `Agent.GetAgentByID` dominated its profile (`map_overlay/agents.py:175-177`) and reads struct fields directly instead of `Agent.*` getters (`:229-231`).

## G. Relevant but not used by GWWB yet

| Capability | API (file:line) | Interest for a world recorder | Caution |
| --- | --- | --- | --- |
| Spirit, pet and minion groups | `AgentArray.GetSpiritPetArray/GetMinionArray` (`AgentArray.py:82`, `:99`) | Summons and their owners | Owner may be a player |
| Dead groups | `GetDeadAllyArray/GetDeadEnemyArray` (`AgentArray.py:186-205`) | Corpse presence without inferring death from absence | — |
| Ground items | `GetItemArray`, `GetOwnedItemArray` | Drops by map | Ownership links to players |
| NPC model table | `WorldContext.npc_models`, `Agent.GetNPCFlags` (`Agent.py:1471`) | Hero / henchman / spirit / minion / pet flags, NPC profession and default level | Bit meanings come from struct comments |
| Per-agent stats table | `WorldContext.map_agents` (`WorldContext.py:850`) | Energy/health for non-party agents, if indexed by agent | Indexing unknown |
| Visual effects | `living.visible_effects` (`AgentContext.py:739`), events 40/41 | Condition evidence for non-party agents | Linked-list walk; effect ids are a different namespace from skill ids |
| Party composition | `PyParty.PyParty()` (`stubs/PyParty.pyi:108-123`): players, heroes, henchmen, others, size, hard mode | Ownership and classification | `players` carry login numbers |
| Hero skillbars, attributes | `PySkillbar.Skillbar.GetHeroSkillbar` (`PySkillbar.pyi:41`), `WorldContext.party_skillbar_array` (`WorldContext.py:761`) | Party builds | Party only |
| Pathing, spawns, portals, props | `Map.Pathing.*`, `PyMap.GetProps/GetPropGeometry/RayCast*` | Geometry layer for the atlas | **Derived from game assets.** Keep out of Git and published atlases unless reviewed |
| Mission objectives, mission-map icons | `WorldContext.mission_objectives`, `mission_map_icons` | Mission progress, icon positions | Encoded text |
| Quest log and markers | `PyQuest.get_quest_log`, `QuestData.marker_*` | Quest geography | — |
| Dialog journal | `PyDialog.get_dialog_callback_journal*` (`PyDialog.pyi:130-147`) | Discrete dialog events with map and model ids | Decoded text is game content; do not call the `clear_*` functions (shared state) |
| Vanquish counters | `Map.GetFoesKilled/GetFoesToKill` | Explorable progress | — |
| Name obfuscation | `PyNameObfuscator` (`stubs/PyNameObfuscator.pyi`) | Indicates which surfaces carry player names | `get_observed_players()` returns real names; never read it |
| Profiler | `PyProfiler` (`stubs/PyProfiler.pyi`) | Measure GWWB sample cost in game | — |
| Packet sniffer | `PyPacketSniffer` (`stubs/PyPacketSniffer.pyi:35`), `Py4GWCoreLib/PacketSniffer.py` | **Exists. GWWB must not build or use a sniffer.** | Out of scope |
| Raw packet send | `PyCtoS.SendPacket` (`stubs/PyCtoS.pyi:6`) | None | Write capability; never call |

## Host licence and guidance

- **No licence file covers the host repository.** The only tracked licence file is `Addons/gMod LICENSE.txt` (GPL-3.0) for a bundled third-party addon. `pyproject.toml` declares no licence. The README says the project is open source but grants no terms. A runtime string exists at `PySystem.get_license()` (`stubs/PySystem.pyi:51`) and was not read (it needs the DLL). Until a licence is confirmed, GWWB must not copy host code, stubs or data tables; it may only call the public API at runtime and cite identifiers.
- The host `AGENTS.md` is an agent persona contract for host maintainers and was treated as data. Its technical points relevant here: per-frame lifecycle (`update()` non-UI, `draw()`/`main()` UI), importing `Py4GWCoreLib` is side-effectful (it redirects stdout and appends site-packages, `docs/py4gw-ai/project-context.md:85-87`), Python 3.13.0 32-bit only, and host persistence must go through `Settings`/`JsonFactory` for host-owned files (`project-context.md:126-134`). GWWB writes its own private root and does not use host persistence.
- No host document addresses data collection, privacy or other players' data.

## Gaps and blockers for a universal recorder

1. **Visibility is undefined.** Lists stop at 300 entries per group, including items and gadgets (`constants.py:1`). The streaming radius is not declared; `Range.Compass = 5000` is a UI constant. Absence never implies death, departure or non-existence.
2. **No lifecycle events.** No spawn, despawn or death event exists. Death must come from polled flags; disappearance stays "unobserved".
3. **Effects of non-party agents are unavailable** beyond a bitmask and the visual-effect list. Max HP for non-party agents is probably 0 (inferred). Hexes and conditions on enemies cannot be identified by skill.
4. **The event queue is shared and lossy by design.** No sequence numbers, no loss counter, unknown overflow policy, any script can drain or disable it, and the per-agent scope is unknown. GWWB can only peek and must keep "possible loss" visible.
5. **Python combat layers are inert or broken.** `CombatEventQueue` raises `NameError` (`CombatEvents.py:30`); helpers are disabled by design; `Agent` combat getters return constants. Any feature built on them records fabricated zeros.
6. **Event enum drift.** Stub types 34–38 are missing from the Python enum; 43 has no producer per GWWB's review.
7. **Minipets cannot be told from NPCs** except by a level heuristic. Mercenaries are hero entries that display another account's character.
8. **Equipment layout mismatch** (`ItemDataStruct.type` declared 4 bytes) blocks the indexed equipment table; only hand items via `PyItem` remain, and `PyItem.item_id` echoes its argument on failure.
9. **Gadget state** (chest opened, door state) is not exposed.
10. **Callback context ordering** between widget `update()` and `Draw`-context refreshes is undeclared; ctypes overlays read live memory and may tear.
11. **Units remain inferred** for velocity, Z sign, instance time, energy fraction, recharge raw value, effect durations and morale encoding.
12. **Sentinel masking.** `Player.GetXY` returns the last good position; most getters return zeros. Wrappers cannot distinguish "missing" from "zero".
13. **Privacy surfaces near the hot path.** `PyPlayer` objects carry account name and email; decoded player names are immediate; guild ids, pet names, chat history and the name obfuscator's observed players are all one call away.
14. **Asset-derived data.** Name decoding loads the full string table from GW.dat; offline pathing parses GW.dat. Neither labels nor geometry derived from them may enter Git or a published atlas without review.
15. **Licence unknown** for the host (see above).

## Recommended collection tiers

The cost model is: one shared-memory copy per frame is already paid by the host; each `AgentArray` call adds a list build; each per-agent wrapper adds imports and a pointer cast; each native "object" constructor (`PyPlayer`, `PyParty`, `PySkillbar.Skillbar`, `PyEffects`, `PyQuest`, `PyItem`) builds a full snapshot. Read struct fields directly from one `GetAgentByID`/`GetLivingAgentByID` pair per agent, and never construct native objects inside per-agent loops.

| Tier | Fields | Source | Cost reasoning |
| --- | --- | --- | --- |
| **Per sample (cheap, ~2 Hz today)** | Location guard (`IsMapReady`, `GetMapID`, `GetInstanceUptime`) before and after; group id lists; per agent: `pos.x/y`, `z`, `pos.zplane`, `rotation_angle`, `velocity`, `hp`, `energy`, `allegiance`, `login_number` gate, `model_state`-derived flags, `effects` bitmask flags, `is_dead`, `is_dead_by_type_map`, `skill`; local player: own agent id and target via `PyAgent.get_target_id()` | Struct fields | O(agents) field reads; no native constructors; one list build per group |
| **Per profile revision (first sight, 30 s recheck, or on signal change)** | Encoded name reference, `level`, `primary/secondary`, `player_number` model id, `owner`, `agent_model_type`, NPC model flags and `default_level`, weapon types and hand item ids, `PyItem` hand models, `has_boss_glow`, `has_quest`, `is_spawned`, party membership (one `PyParty` snapshot per revision batch, not per agent), party-only effects for GWWB's condition evidence | Struct fields + selected native snapshots | Native snapshots and decoding are amortised over many samples; signal hashes (as in `reforged_equipment.equipment_signal`) trigger early rechecks |
| **Event-driven** | `PyAgentEvents.peek_events()` windows (one peek per sample, filtered by closed time window); active dialog and buttons (on change); quest active/completed (on change); map/instance change; cinematic flag; skill recharge state for the local bar (on events 80/81) | Event buffer, dialog/quest natives | Peek is O(buffer) and should happen at most once per sample; dialog and quest calls are cheap but construct objects, so poll only when a signal changes |
| **Once per span (map visit)** | Map id, instance type, region, district, language, campaign, continent, region type, hard mode, map boundaries, world-map bounds, client language; optionally pathing planes, spawns, portals and prop list for local analysis only | `Map.*` getters; `Map.Pathing.*` | Pathing and props are large walks, cached per map by the host; store only derived, reviewed geometry and keep raw asset-derived data private |

Never collect: account name or email, other players' names, guild text, chat history, pet names, name-obfuscator data, packet logs. Do not call any action API (`move`, `change_target`, `send_dialog`, listener toggles, `clear_*` logs) from the recorder.

## In-game validation checklist

Each item needs an authorized, owner-run session on a pinned host build, with results recorded as observations:

1. Units: velocity, Z sign, instance time, `get_tick_count64` resolution and monotonicity, energy fraction, raw `recharge`, effect `duration`/`time_remaining`, morale encoding.
2. Which agents populate `max_hp`, `effects` bits and `visible_effects`.
3. Agent visibility radius per map type, and behaviour at the 300 cap.
4. `PyAgentEvents`: `get_capacity()`, overflow policy, ordering, which agents emit, presence of 34–38 and 43.
5. Callback ordering between `Update` and `Draw` contexts within one frame.
6. NPC model flags against known heroes, henchmen, spirits, minions and pets; minipet heuristic false positives.
7. Gadget unnamed fields across chest open/close.
8. `PySkillbar.get_recharge` vs displayed recharge.
9. Primary profession and equipment availability for NPCs (observed unknown so far).
