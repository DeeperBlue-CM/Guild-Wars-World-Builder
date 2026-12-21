# Using the World Recorder

The World Recorder notes what your game client shows around you while you play: NPCs, enemies, allies, summons and objects, plus events such as skills and deaths. You do not need to plan a visit or reserve anything.

1. Press **Start Recording**.
2. Play normally. You can change maps; each map gets its own segment.
3. Press **Stop & Save** when you are done. Wait until the window says **Saved locally**.

## What the window shows

| Line | Meaning |
| --- | --- |
| Map name | The map you are on. **Map 430** means the name is not available. **Map unknown** means the game has not reported a map, for example during loading. |
| Status | One of the states below. Each has a text marker, so it does not depend on color. |
| Around you now | Shown while recording. Counts from the most recent sample only, not totals. **NPCs or minipets** cannot be told apart reliably. **Allies** includes neutral characters. **Summons** covers spirits, pets and minions. **Objects** covers gadgets and items on the ground. |
| Map layer | **Map layer: On** paints, on the game's mission map (U): `[#] walked` (teal) for places walked in saved recordings, `[.] compass range` (pale blue) for places only within compass range, `[+] new` (gold) for places walked in this recording and never before. Anything else stays unpainted: unknown, not unexplored. Press the button to turn it off; the choice is kept. Shown only inside Py4GW. |
| Coverage Map | **Coverage Map** builds a page from your saved recordings and opens it in your browser. A blank area means no evidence, not an empty place. A festival outpost is labelled with its event and shown apart from the regular town. |

A dash (**—**) means the value is unknown. It is never a hidden zero.

## States

| Status | What it means | What to do |
| --- | --- | --- |
| `[ ] Ready` | A map is loaded and nothing is recording. | Press **Start Recording**. |
| `[..] Waiting for map` | No map is loaded yet. | Wait, or press **Start Recording** now. Recording begins once the map has loaded. |
| `[..] Waiting for the recordings folder` | Another GWWB recorder holds the recordings folder: another game window, or a previous copy of the widget that is still closing. Nothing is recording here. | Nothing: GWWB tries again every 2 seconds. If it stays, close the other game window. |
| `[REC] Recording 04:32` | Recording is running. The time stops while a map loads. | Press **Stop & Save** when done. |
| `[...] Saving…` | The recording is being written. There is no button during this step. | Keep the game open until it ends. |
| `[OK] Saved locally` | The recording is complete on this computer. | Nothing. You can start another one. |
| `[!] Incomplete recording` | Recording stopped early, usually because the disk was too slow or full. The part that was safely written is kept and marked incomplete. | Read the red line and the hint under it. Free some disk space, then start again. |
| `[!] Something went wrong` | An action did not finish. | Follow the hint. Reload the widget if it repeats. |
| `[SIM] Simulation` | The data is invented for testing. It is not your game. | Turn it off in **Details → Technical details** with **Leave simulation**. |

## Where recordings are saved

Everything stays on your computer in `%LOCALAPPDATA%/GWWB/sessions`. There is one folder per source (`py4gw-reforged` for the game, `synthetic` for simulation):

- `saved` holds complete recordings.
- `partial` holds incomplete recordings.
- `maps` holds one decor snapshot per map and recording: trees, lights, festival decorations and other map props, as the game lists them. **Technical details** shows **Map decor saved for N maps**. A failed decor read never stops a recording.
- `clock` holds the UTC minute each part of a recording started, so festival and event dates can be recognised ([ADR 0003](adr/0003-calendar-context.md)).
- `progress` holds your quest log and mission progress when each part started and whenever they changed, as numbers only, so recordings can show which quests change a map ([ADR 0007](adr/0007-quest-and-story-progress.md)).
- `journal` holds a recording in progress. Damaged files that could not be read are renamed there with a `.damaged` ending and are never deleted.

Nothing leaves your computer unless you turn on **Share recordings** in Details.

## Recovering after a problem

- **The game or widget closed during a recording.** Open the widget again. The unfinished recording is checked automatically and saved as an incomplete recording. **Details** shows how many were recovered.
- **Incomplete recording after Stop & Save.** The verified part is kept in `partial`. Check free disk space, then start a new recording.
- **Damaged recordings set aside.** These could not be read. They stay in the `journal` folder so nothing is lost. Do not edit them; keep them if you want someone to look at them.
- **The widget says the folder is already in use.** Another copy of the widget is recording. Close it first.

## Share recordings

**Details → Share recordings** is off until you choose a synced folder the GWWB owner shared with you and agree. Only recordings saved after you agree are copied, with their decor and start times. **Pause sharing** keeps later recordings private; **Withdraw shared recordings** deletes the files this computer put in the folder. See the [tester guide](tester-guide.md) and [ADR 0006](adr/0006-shared-folder-contributions.md).

## Details

Press **Details** for your saved recordings, the last recording's result, recovered and damaged counts when there are any, **Share recordings**, and the **Widget build** line: the id of the code running and the time it was loaded. `package_widget.py` prints the same id for each package. If the widget files change on disk after loading, a gold line asks you to disable and enable the widget. **Not available on this Py4GW, recorded as unknown: …** lists host features this Py4GW lacks; recording still works.

**Technical details**, at the bottom of Details, is for field tests and bug reports: source, map id, sampling interval, samples, tracks, segments, maps visited, events, rows saved and still waiting, slowest sample and slowest write, map decor, **Quest context saved** with the quests naming this map and the slowest quest read, the map layer counts and the last sample by kind. When nothing is recording it also opens **Legacy visit plans** (the older planned-visit notebook) and switches **Simulation mode** on or off.
