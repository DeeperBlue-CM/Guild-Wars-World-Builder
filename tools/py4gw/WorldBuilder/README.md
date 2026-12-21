# GWWB · World Recorder for Py4GW Reforged

**Experimental.** The widget opens **GWWB — World Recorder**. One **Start Recording** captures everything the host reports around you at the same time: your own character, party members, NPCs, enemies, summons and objects, plus combat events, across map changes. Nothing records until you press the button. Nothing leaves your computer unless you turn on **Details → Share recordings** ([tester guide](../../../docs/tester-guide.md)). The archive contains no game files, Py4GW libraries, keys or recordings.

1. Enable **GWWB | World Recorder** in the Py4GW widget list. Inside Py4GW the game is the source. Outside it, or when the host cannot be read, the window says so and uses **[SIM] Simulation**, which is invented data.
2. Press **Start Recording**, play, then press **Stop & Save** and wait for **Saved locally**.
3. Recordings are in `%LOCALAPPDATA%/GWWB/sessions/py4gw-reforged/` (`saved`, `partial`, `journal`). Keep them private.

Read [the user guide](../../../docs/world-recorder-ui.md) for every state and recovery step, [the session format](../../../docs/world-session.md) for the data, and [the field test](../../../docs/field-test-world-recorder.md) for the first in-game check. An aggregate report that holds no names, coordinates or paths is available with `python -B tools/py4gw/session_report.py <manifest.json>` from the repository root.

What is not recorded: other players (they are left out before anything is written), account details, chat, guild text and pet names. Unknown stays unknown: a missing profession, weapon or health value is never written as zero, a disappearance is not a death and a first sighting is not a spawn.

**Details → Simulation mode** switches to the invented world and is remembered in `%LOCALAPPDATA%/GWWB/recorder.json`. **Details → Legacy visit plans** opens the older planned-visit notebook. The two do not share files.

## Legacy visit plans

The older notebook records one category per planned visit. It is kept for existing plans and reservations until a tested migration exists. It opens from **Details → Legacy visit plans** and is documented in [the legacy notebook guide](../../../docs/legacy-visit-notebook.md).
