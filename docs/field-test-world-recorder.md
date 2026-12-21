# Field test · World Recorder

This is the first owner-run check of the World Recorder in the real Py4GW Reforged host. It takes about 15 minutes. The tester plays; nobody else controls the character or starts a recording. Recordings stay on the tester's computer and never enter Git, issues or shared folders. Only the aggregate report described at the end may be shared, after the tester reads it.

## Before you start

- The widget folder `Widgets/WorldBuilder` holds the version under test. Its `GWWB.py` starts with `"""Reforged widget entry point. Importing it does not start a recording."""`.
- Have a character with at least one hero or henchman available, in an outpost next to an explorable area with enemies.
- Close any other copy of the GWWB widget.

## Scenario

| Step | Do | Expect | Note |
| --- | --- | --- | --- |
| 1 | Start the game with the widget enabled, then also enable **GWWB \| World Recorder** in the Py4GW widget list if it is off. | A small window **GWWB — World Recorder**. Status `[ ] Ready` or `[..] Waiting for map`. No `[SIM] Simulation` line. Nothing is recording yet. | If `[SIM]` shows, open **Details**, press **Leave simulation** and note the message shown. If **Waiting for the recordings folder** shows, note whether it clears by itself within a few seconds, and whether another game window was open. |
| 2 | In the outpost, with your party, press **Start Recording**. Stand still for 20 seconds, then walk for 20 seconds. | `[REC] Recording` with a running clock. **Around you now** shows numbers, not dashes, after the first second. | Note the counts once. They should roughly match what your compass shows. |
| 3 | Enter the explorable area. | During loading the clock pauses and the map line says **Map unknown** or the new map. Recording continues on the new map without a click. | Note whether the window froze or the game stuttered. |
| 4 | Fight one or two groups for 1 to 2 minutes. Use several skills. Let heroes cast. Pick up one drop. Open a chest if one is near. | In **Details → Technical details**, **Events** increases during combat. **Enemies** rises and falls as groups appear and die. | Note any visible stutter, and the frame rate if you see it. |
| 5 | Press **Stop & Save**. | `[...] Saving…` with no button, then `[OK] Saved locally`. | Note how long saving took. |
| 6 | Open **Details**, then **Technical details**. | Details: saved recordings at least 1 and the **Widget build** line. Technical details: samples, segments, maps visited (at least 2), rows on disk, slowest sample in ms, slowest write in ms. **Map decor saved for 2 maps** (or more) with a number of props. **Quest context saved** at least 2 (one per map), with the number of quests naming the current map. | Write down the **Widget build** id, the slowest sample, slowest write, decor and quest "slowest read" values, and **Incomplete host reads skipped** if it shows. |
| 6e | Optional: during a recording, accept or abandon a quest, wait 10 seconds, then **Stop & Save**. | **Quest context saved** goes up by one within 5 seconds of the change. | Note the quest and map in your private notes, not in an issue. |
| 6b | Press **Coverage Map**. | `Building the coverage map…`, then your browser opens **GWWB Coverage Map** with your maps. A festival outpost is labelled, for example *Wintersday variant of map 449*. | Note if the browser does not open, and the message shown instead. |
| 6c | Open the mission map (U). Zoom in and out, and drag it. Then press **Start Recording**, walk somewhere new for 30 seconds with the map open, and press **Stop & Save**. | Teal areas sit on the paths you walked before, pale blue around them. While recording, gold areas follow you where you had never been. They stay aligned when you zoom or drag. In **Details**: **Map layer … walked · … compass · … new cells** and a **slowest draw** value. | Note any offset, areas drawn as outlines instead of fills, a stutter when the map opens, and the slowest draw. A gold `[!] The map layer stopped` line means drawing failed: copy it. |
| 6d | Optional, testers only: **Details → Share recordings**. Paste the synced folder path, **Check folder**, read the list, **I agree**. Record 20 seconds and **Stop & Save**. | **On. Recordings shared 1 · waiting 0** shortly after saving. The folder holds `gwwb-share-v1/<16 characters>/sessions/…`. | Note the time until it shows as shared, and any gold `[!]` line. |
| 7 | Press **Start Recording** again, walk for 20 seconds, then disable the widget in the Py4GW list while it records. Enable it again. | The widget reopens at `[ ] Ready`. **Details** shows **Recovered 1** or an incomplete recording. Nothing is reported damaged. | This checks recovery after an interruption. |
| 8 | Optional: open **Details**, press **Legacy visit plans**. | The older planned-visit notebook opens in its own window. Press the button again to close it. | Only check that it opens and closes. |
| 9 | Disable the widget. | The window closes without an error. | |

Stop at any step that shows a red `[!]` line. Copy the red line and the hint under it into your notes; they never contain private paths or names.

## Festival recording (Wintersday until early January)

Festival outposts are separate maps. Each recording that enters one keeps its NPCs in the session and its decor in a separate snapshot. Both stay apart from the regular population of the same town.

1. Travel to a festival outpost, for example Kamadan, Lion's Arch, Ascalon City, Droknar's Forge or Eye of the North during Wintersday.
2. Press **Start Recording** after the map has loaded, then walk slowly through the whole outpost, close to NPC groups and decorations, for 3 to 5 minutes. Stop next to festival vendors and quest givers for a few seconds each.
3. Press **Stop & Save**. In **Details**, check **Map decor saved for 1 maps** or more.
4. Later, after the festival, record the same towns once in their regular version: the report then lists which models only appeared during the festival.

## What to send back

Send your notes, and say that the recordings are ready. The maintainer then runs, on your computer and only with your agreement:

```powershell
python -B tools/py4gw/session_report.py "$env:LOCALAPPDATA\GWWB\sessions\py4gw-reforged\saved\<manifest>.json"
```

The report holds counts and known-value shares per population: no names, name references, model ids, coordinates, file paths or session ids. Read it before it is shared. Use `--partial` for the recording from step 7 in the `partial` folder. For festival recordings the maintainer also runs `python -B tools/py4gw/population_report.py`, which prints counts per place and season and keeps its detailed JSON on your computer.

## What the test settles

The report and notes answer, as observations for this host build only:

- whether one recording holds the local character, party, NPCs, enemies, summons and objects together, across a map change;
- how often each field is known, for example health, energy, profession and equipment per population;
- the real sample gaps at the default interval of 500 ms, and the slowest sample and write times on this computer;
- which event codes the host produced, and whether any queue or array risk was flagged;
- whether recovery after an interrupted recording keeps the verified part.

It does not settle the compass radius, the visibility rules, units for velocity or Z, or the meaning of the plane field. Those stay listed as open items in [the capability matrix](host-capabilities.md#in-game-validation-checklist).
