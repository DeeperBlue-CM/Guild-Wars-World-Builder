# Field test · World Recorder

This is the first owner-run check of the World Recorder in the real Py4GW Reforged host. It takes about 15 minutes. The tester plays; nobody else controls the character or starts a recording. Recordings stay on the tester's computer and never enter Git, issues or shared folders. Only the aggregate report described at the end may be shared, after the tester reads it.

## Before you start

- The widget folder `Widgets/WorldBuilder` holds the version under test. Its `GWWB.py` starts with `"""Reforged widget entry point. Importing it does not start a recording."""`.
- Have a character with at least one hero or henchman available, in an outpost next to an explorable area with enemies.
- Close any other copy of the GWWB widget.

## Scenario

| Step | Do | Expect | Note |
| --- | --- | --- | --- |
| 1 | Enable **GWWB \| World Recorder** in the Py4GW widget list. | A small window **GWWB — World Recorder**. Status `[ ] Ready` or `[..] Waiting for map`. No `[SIM] Simulation` line. Nothing is recording yet. | If `[SIM]` shows, open **Details**, press **Leave simulation** and note the message shown. |
| 2 | In the outpost, with your party, press **Start Recording**. Stand still for 20 seconds, then walk for 20 seconds. | `[REC] Recording` with a running clock. **Seen in last sample** shows numbers, not dashes, after the first second. | Note the counts once. They should roughly match what your compass shows. |
| 3 | Enter the explorable area. | During loading the clock pauses and the map line says **Map unknown** or the new map. Recording continues on the new map without a click. | Note whether the window froze or the game stuttered. |
| 4 | Fight one or two groups for 1 to 2 minutes. Use several skills. Let heroes cast. Pick up one drop. Open a chest if one is near. | **Events** increases during combat. **Enemies** rises and falls as groups appear and die. | Note any visible stutter, and the frame rate if you see it. |
| 5 | Press **Stop & Save**. | `[...] Saving…` with no button, then `[OK] Saved locally`. | Note how long saving took. |
| 6 | Open **Details**. | Samples, segments, maps visited (at least 2), rows on disk, slowest sample in ms, slowest write in ms, saved recordings at least 1. | Write down the slowest sample and slowest write values. |
| 7 | Press **Start Recording** again, walk for 20 seconds, then disable the widget in the Py4GW list while it records. Enable it again. | The widget reopens at `[ ] Ready`. **Details** shows **Recovered 1** or an incomplete recording. Nothing is reported damaged. | This checks recovery after an interruption. |
| 8 | Optional: open **Details**, press **Legacy visit plans**. | The older planned-visit notebook opens in its own window. Press the button again to close it. | Only check that it opens and closes. |
| 9 | Disable the widget. | The window closes without an error. | |

Stop at any step that shows a red `[!]` line. Copy the red line and the hint under it into your notes; they never contain private paths or names.

## What to send back

Send your notes, and say that the recordings are ready. The maintainer then runs, on your computer and only with your agreement:

```powershell
python -B tools/py4gw/session_report.py "$env:LOCALAPPDATA\GWWB\sessions\py4gw-reforged\saved\<manifest>.json"
```

The report holds counts and known-value shares per population: no names, name references, model ids, coordinates, file paths or session ids. Read it before it is shared. Use `--partial` for the recording from step 7 in the `partial` folder.

## What the test settles

The report and notes answer, as observations for this host build only:

- whether one recording holds the local character, party, NPCs, enemies, summons and objects together, across a map change;
- how often each field is known, for example health, energy, profession and equipment per population;
- the real sample gaps at the default interval of 500 ms, and the slowest sample and write times on this computer;
- which event codes the host produced, and whether any queue or array risk was flagged;
- whether recovery after an interrupted recording keeps the verified part.

It does not settle the compass radius, the visibility rules, units for velocity or Z, or the meaning of the plane field. Those stay listed as open items in [the capability matrix](host-capabilities.md#in-game-validation-checklist).
