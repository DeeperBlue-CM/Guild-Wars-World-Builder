# Project status

**27 December 2026.** Start here to see what exists, what is being built and what comes next. Then read [how it works](how-it-works.md) and, to take part, [CONTRIBUTING](../CONTRIBUTING.md). The [roadmap](roadmap.md) holds the detailed design of each step.

## The project in short

GWWB watches what the Guild Wars client already shows around the player, saves it as evidence, and lets you look at it offline. The aim is to learn how the world works: who stands where, what changes with a quest, a festival or Hard Mode, and which areas nobody has observed yet.

It only observes. It never moves a character, presses a key, sends a packet or changes a game file. What it could not see stays **unknown**, never zero and never "absent".

| Part | What it does | Language |
| --- | --- | --- |
| World Recorder | A widget inside Py4GW Reforged that records about twice a second | Python 3.13, 32-bit |
| Offline tools | Coverage map, reports, quality check, replay atlas, dataset extraction | Python, HTML |
| Rust kit | A second, independent reader that checks recordings | Rust |

## Done: on `main` today

- **One recording for everything around you:** your character, party, NPCs, enemies, summons and objects, across map changes. Format `gwwb-session` v1 ([ADR 0001](adr/0001-unified-world-session.md)).
- **Two independent readers**, Python and Rust, that agree on valid and damaged recordings.
- **Recovery** of a recording that was interrupted.
- **Coverage map** in the browser, and a layer on the in-game mission map that shows where you walked ([ADR 0004](adr/0004-in-game-map-layer.md)).
- **Festivals kept apart:** a Wintersday town is not mixed with the regular one ([ADR 0002](adr/0002-map-decor-and-seasonal-context.md), [ADR 0003](adr/0003-calendar-context.md)).
- **Incomplete reads skipped**, so that one NPC is not split into several tracks ([ADR 0005](adr/0005-incomplete-host-reads.md)).
- **Quest log and mission progress** kept beside each recording, as numbers ([ADR 0007](adr/0007-quest-and-story-progress.md)).
- **Tester package**, tester guide and opt-in sharing through a synced folder ([ADR 0006](adr/0006-shared-folder-contributions.md)). See the warning under [Known limits](#known-limits).

The owner has recorded more than ten maps in game. No outside tester has used it yet.

## In progress: not on `main` yet

This work exists, is tested on invented data, and is being checked by a second reviewer before it is published. Most of it has not been checked in game. It changes about 180 files, so please read [what not to work on](../CONTRIBUTING.md#what-not-to-work-on) before you edit the recorder or the dataset tools.

| Work | What it brings | State |
| --- | --- | --- |
| Automatic recording | Each map you enter becomes its own recording. **Pause** and **Resume** replace Start and Stop. Normal and Hard Mode are told apart. Your own moves and skills go into a separate file that is never shared. | Built, last corrections under review |
| Reliability | A slow disk, a full disk, a crash or an unexpected error is named, and no longer loses data silently or stops the recording. | Built, last corrections under review |
| Safer sharing | Only recordings that *begin* after you agree are shared. Pause and withdrawal survive a crash. A recording whose timing is doubtful stays on the tester's computer. | Built, last corrections under review |
| Local world base | Compares your visits to one map and says what changed, with the evidence, and what could not be judged. | Built, last corrections under review |
| World replay | Plays a recording, or a run of several maps, in the browser. | Built |
| Run library | Finds, filters and compares runs. | Built |
| Names catalogue | Shows names instead of numbers, from a private local list. | Built, not yet compared with real recordings |

## Next

In this order. There are no dates: a step starts when the one before it is checked.

1. **Finish the reviews** of the work above, and test all of it together.
2. **Publish it on `main`** with a new tester package.
3. **Check it in game:** cost of each read, crowded towns, long sessions, real quests and festivals ([field test](field-test-world-recorder.md)).
4. **Try sharing through a real cloud folder**, then invite 3 to 5 testers.
5. **Use the feedback** to correct the recorder before more people install it.

## Later

These are ideas with open questions, not promises.

- Join the pieces of one NPC that left and came back.
- Study which quests change a map, and how.
- Record equipment and dialogue openings, if the host can provide them reliably.
- Recognise activities, such as one dungeon floor or one fight.
- Show coverage on the compass and the world map.
- Combine the contributions of several players into one shared map. Withdrawal, privacy and abuse limits come first. There is no public service today.
- Learn from recorded runs in a simulation only ([session datasets](session-datasets.md)). Controlling the game is not planned.

## Known limits

- **Keep sharing off in the version on `main`.** In rare cases it can share a recording that began shortly before the tester agreed, and a withdrawal can be lost if its settings cannot be saved. Both are corrected in the work above.
- Tried on one computer and one Py4GW version only.
- The meaning of some game values is not confirmed: compass range, floor numbers, some quest states ([host capabilities](host-capabilities.md)).
- The number of tracks is not the number of NPCs. An NPC that disappears for a moment can come back under a new number.
- The older replay atlas is still in French.
- GWWB runs inside Py4GW, a third-party tool. Using it can put a game account at risk: read the notice in the [tester guide](tester-guide.md) first.
