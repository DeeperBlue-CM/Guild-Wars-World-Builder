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
| Seen in last sample | Counts from the most recent sample only, not totals. **NPCs or minipets** cannot be told apart reliably. **Allies** includes neutral characters. **Summons** covers spirits, pets and minions. **Objects** covers gadgets and items on the ground. |
| Events | Events recorded so far in this recording. |
| Coverage | **Coverage unknown** unless a real total is available. Open **Coverage Map** to see where you have recorded. A blank area means no evidence, not an empty place. |

A dash (**—**) means the value is unknown. It is never a hidden zero.

## States

| Status | What it means | What to do |
| --- | --- | --- |
| `[ ] Ready` | A map is loaded and nothing is recording. | Press **Start Recording**. |
| `[..] Waiting for map` | No map is loaded yet. | Wait, or press **Start Recording** now. Recording begins once the map has loaded. |
| `[REC] Recording 04:32` | Recording is running. The time stops while a map loads. | Press **Stop & Save** when done. |
| `[...] Saving…` | The recording is being written. There is no button during this step. | Keep the game open until it ends. |
| `[OK] Saved locally` | The recording is complete on this computer. | Nothing. You can start another one. |
| `[!] Incomplete recording` | Recording stopped early, usually because the disk was too slow or full. The part that was safely written is kept and marked incomplete. | Read the red line and the hint under it. Free some disk space, then start again. |
| `[!] Something went wrong` | An action did not finish. | Follow the hint. Reload the widget if it repeats. |
| `[SIM] Simulation` | The data is invented for testing. It is not your game. | Turn it off in **Details** with **Leave simulation**. |

## Where recordings are saved

Everything stays on your computer in `%LOCALAPPDATA%/GWWB/sessions`. There is one folder per source (`py4gw-reforged` for the game, `synthetic` for simulation):

- `saved` holds complete recordings.
- `partial` holds incomplete recordings.
- `journal` holds a recording in progress. Damaged files that could not be read are renamed there with a `.damaged` ending and are never deleted.

Nothing is uploaded or shared by the World Recorder.

## Recovering after a problem

- **The game or widget closed during a recording.** Open the widget again. The unfinished recording is checked automatically and saved as an incomplete recording. **Details** shows how many were recovered.
- **Incomplete recording after Stop & Save.** The verified part is kept in `partial`. Check free disk space, then start a new recording.
- **Damaged recordings set aside.** These could not be read. They stay in the `journal` folder so nothing is lost. Do not edit them; keep them if you want someone to look at them.
- **The widget says the folder is already in use.** Another copy of the widget is recording. Close it first.

## Details

Press **Details** for the technical view: source, sampling interval, samples, segments, maps visited, rows saved and still waiting, slowest sample and slowest write, recovered and damaged counts and the number of saved recordings. When nothing is recording you can also open **Legacy visit plans** (the older planned-visit notebook) or switch **Simulation mode** on or off.
