# How GWWB works

**27 December 2026.** This page explains the code that is on `main`. Work that is not published yet is listed in the [project status](project-status.md). To change something, continue with the [development guide](development-guide.md).

## The idea

A Guild Wars player sees a small part of the world at a time: what stands near the character. GWWB writes down that part, twice a second, with its time and its gaps. Many recordings together can then answer questions that one visit cannot: does this NPC always stand here? Does this quest change the enemies? Which areas has nobody walked yet?

Two choices shape everything else:

- **Evidence first.** The recorder saves what it saw and what it could not see. Conclusions are drawn later, by separate tools, and can be drawn again when we learn more.
- **No control.** GWWB reads. It never plays, clicks, sends packets or changes the game.

## The path of the data

```text
Guild Wars client
      │  read in memory by the host
Py4GW Reforged                      third party, not in this repository
      │  Python objects, on the game's own thread
World Recorder widget               tools/py4gw/WorldBuilder/
      │  one sample every 500 ms, then a background thread writes it
Recordings on your disk             %LOCALAPPDATA%\GWWB\
      │
      ├── coverage map, layer on the mission map
      ├── reports, quality check
      ├── dataset extraction          tools/dataset/
      ├── Rust reader                 tools/kit/
      └── optional copy to a folder the tester chose
```

The two halves meet only in the files. An offline tool never needs the game, and the recorder never waits for an offline tool.

## Inside the widget

Py4GW Reforged loads `GWWB.py` and calls it many times a second, on the game's own thread. All modules named here are in [`gwwb_world/`](../tools/py4gw/WorldBuilder/gwwb_world/).

| Role | Module | What to know |
| --- | --- | --- |
| Entry point | [`GWWB.py`](../tools/py4gw/WorldBuilder/GWWB.py) | Keeps one live copy of the app in the game, even when the host loads the file twice |
| Application | `world_app.py` | Receives the clicks, chooses the live game or the simulation |
| Window | `world_view.py` | Only draws a dictionary of values. It never reads the game or the disk |
| Recorder | `world_recorder.py` | Decides when to sample, when to end a span, when to stop |
| Game source | `world_reforged.py` | The only module that reads the game for the World Recorder's samples. It receives the host's objects, it does not import them |
| Invented source | `world_synthetic.py` | A small fictional world with the same functions as the game source |
| Identity | `world_book.py` | Gives each observed subject a number inside one span |
| Format | `world_schema.py`, `world_delta.py` | Allowed fields, and the encoder that keeps only changes |
| Storage | `world_store.py` | Journal, sealed files, reading back, recovery |
| Files beside a recording | `world_props.py`, `world_clock.py`, `world_progress.py` | Map decor, start time, quest log |
| Festival | `world_context.py` | Tells a festival version of a town from the regular one |
| Coverage | `world_coverage.py`, `world_overlay.py`, `exploration.py` | The browser page and the layer on the mission map |
| Sharing | `world_share.py` | Copies recordings to a synced folder, only after the tester agreed |

`world_reforged.py` and `world_synthetic.py` offer the same functions. This is why almost everything can be developed and tested without the game.

The other modules in the folder belong to the **legacy notebook**, an older recorder that took one category per planned visit. It still opens from **Details → Legacy visit plans**. The World Recorder reuses a few of its building blocks, such as `visit.py`, `board.py`, `profiles.py` and the `reforged_*.py` files, so changing those affects both.

## One sample, step by step

The host calls the widget many times a second. Every 500 ms the recorder takes one sample:

1. **Where are we?** Map, time in this instance, and whether the map is ready.
2. **Read the subjects.** The host gives lists of allies, neutrals, enemies, spirits and pets, minions, NPCs and miniatures, objects and items on the ground. Other players are dropped here, before anything is kept.
3. **Is the read complete?** A ready map always holds the player. A read without the player is skipped, not saved as an empty world.
4. **Who is who?** Each subject keeps its number while the host keeps showing it with the same kind and model.
5. **Still the same map?** The place is checked again after the read. If it changed, the sample is thrown away.
6. **Encode.** Only what changed since the last sample is kept. The result is decoded again and compared before it is accepted.
7. **Hand over.** The row goes into a queue. A background thread writes it to disk and waits until the disk has it.

The game's own thread does steps 1 to 6, so they must be fast. It never waits for the disk. If the disk falls about four minutes behind, the recording stops and what was saved is kept as incomplete.

## Words you will meet

| Word | Meaning |
| --- | --- |
| **Session** | One recording, from **Start Recording** to **Stop & Save** |
| **Span** | One uninterrupted look at one map. A loading screen, a map change, a gap of more than 1.5 seconds or a failed read ends it |
| **Track** | One subject inside one span. **It is not a person:** the same NPC gets a new number in the next span, or after leaving and coming back |
| **Profile** | What rarely changes: model, level, professions, equipment, role in the party |
| **State** | What changes often: position, health, movement, conditions |
| **Event** | A skill, an attack, damage or an effect, with its own time |
| **Model** | The game's number for a type of creature or character. Many subjects can share one |
| **Plane** | A height layer reported by the game. We have not proven that it is a floor |
| **Side file** | A small file beside a recording: decor, clock or quest log |

## What is recorded, and what is not

| Subject | Recorded |
| --- | --- |
| Your character | Position, movement, health, energy, skill bar, attributes, target, recharge |
| Party members, NPCs, enemies, summons | Position, movement, health when the game knows it, visible conditions, model, level, professions |
| Chests, doors and other objects, items on the ground | Kind and position; a model number when the host gives one |
| Events | Skills, attacks, damage and effects between recorded subjects |
| The map | Decor once per map, festival variant when the host knows it |
| Progress | Quest numbers and their state, missions done. Numbers only |

**Never recorded:** other players, account or character names, chat, guild text, pet names, passwords, network packets.

**Not available yet:** reliable equipment, the text or choices of dialogues, whether a chest was opened, and which enemies belong to one group.

## Files on disk

```text
%LOCALAPPDATA%\GWWB\
  recorder.json                 your choices: simulation, map layer
  share.json                    sharing settings, if you turned it on
  sessions\py4gw-reforged\
    journal\                    the recording in progress
    saved\                      complete recordings
    partial\                    interrupted recordings, still verified
    maps\  clock\  progress\    side files
  coverage\                     the coverage page
```

A recording is one **manifest** (`.json`) and one or more **segments** (`.gws`). Each file is named after the SHA-256 of its own content, so a changed file no longer matches its name and is refused.

While you play, rows go into a **journal** in which each line contains a digest of the line before. After a crash, GWWB reads the journal up to the last good line and saves it as a partial recording. A journal that cannot be read is renamed `.damaged` and never deleted.

Everything in this folder is private. The exact rules are in the [session format](world-session.md).

## How offline tools read it

`world_store.load_session` is the only way in for Python. It checks the names, the digests, the order and every value, then rebuilds each sample. The Rust kit does the same work with separate code. When both agree, a mistake in one of them is less likely to go unnoticed.

| Tool | Answers |
| --- | --- |
| [`session_report.py`](../tools/py4gw/session_report.py) | What is in this recording? Counts only |
| [`session_audit.py`](../tools/py4gw/session_audit.py) | How good are my recordings? Gaps, empty reads, split tracks |
| [`coverage_map.py`](../tools/py4gw/coverage_map.py) | Where did I walk, and what was within range? |
| [`population_report.py`](../tools/py4gw/population_report.py) | Which models were seen, by place and season? |
| [`tools/dataset/build.py`](../tools/dataset/build.py) | Runs, decisions and outcomes for research ([D1](dataset-d1.md)) |
| `cargo run -- session FILE` | Is this recording valid, according to the second reader? |

## Sharing

Sharing is off by default. When a tester turns it on, GWWB copies new recordings to a folder on the tester's own computer. The tester's Drive, OneDrive or Dropbox app sends them, not GWWB. The owner collects them with [`collect_shared.py`](../tools/py4gw/collect_shared.py), which treats every incoming file as untrusted. There is no GWWB server.

Keep sharing off for now: see the [known limits](project-status.md#known-limits).

## Reading the results correctly

Most wrong conclusions come from these five mistakes:

1. **Treating unknown as zero.** A missing health value is not a dead creature.
2. **Treating "not seen" as "not there".** The compass has a range, and the host has limits.
3. **Treating a track as an individual.** One NPC can have several tracks.
4. **Treating the first sighting as an appearance**, or the last one as a death.
5. **Mixing contexts.** Wintersday, a quest in progress or Hard Mode can each change a map.
