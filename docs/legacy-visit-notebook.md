# Legacy visit notebook

The older notebook records one category per planned visit. It is kept for existing plans and reservations until a tested migration exists. Open it from **Details → Legacy visit plans** in **GWWB — World Recorder**. Its interface is in French: each label is given here in bold as it appears, with an English gloss the first time.

## GWWB · Carnet de visites (visit notebook)

**Détail du relevé** (sample details) · During an enriched Reforged visit, this button separates the last sample from the visit total. The fractions count the NPCs kept, including those that share a name. The delay shown is the maximum age of the cached profiles at the time of the sample. A hand without a known model can be unreadable. Indirect conditions are split into evidence at the last sample, earlier evidence and no evidence. Earlier evidence does not date the end of the condition. These local indicators contain no name or identifier and do not change the visit file.

**Experimental version · Local simulation by default.** The widget uses the Reforged widget manager. The archive ships no connection to the game, no Py4GW library, no key and no visit data. A limited trial replayed NPC and enemy visits on two maps. Full coverage remains to be checked.

## Record on the current map

In an authorised Reforged install, check the **Py4GW Reforged** banner. If the notebook shows **Simulation** in local mode, choose **Ouvrir mon plan réel** (open my real plan). This button starts no visit. It reuses the existing plan, or prepares eight missions on maps 280 and 430 if the real folder is empty. An unreadable plan or an incomplete folder needs a check.

Go to a map of the plan and choose **Enregistrer les PNJ** (record NPCs) or **Enregistrer les ennemis** (record enemies). The button reserves the visit if needed. Only one category is recorded at a time. Wait for **Visite en cours** (visit in progress), then choose **Terminer et déposer** (finish and submit) before changing map. After submitting, regenerate **Atlas hors ligne** (offline atlas). If start-up fails, read the local code in `%LOCALAPPDATA%/GWWB/widget-status.json`.

## Walkthrough

**Journal enrichi** (enriched log) · NPC and enemy missions produce a v4 visit, in simulation and with the Reforged source. To try the 32 action types in simulation, reserve map 16, start, and let it run for at least 15 seconds before finishing. Open the atlas, choose the visit, then **Journal** (log). Filter by action, select an impact and follow one of the markers. The card gives the latest measurements and the profile revisions. Exchanges and quests are dated too. An unknown condition stays distinct from an absent condition.

1. In an already authorised Reforged install, the expected layout is `Widgets/WorldBuilder/.widget`, `Widgets/WorldBuilder/GWWB.py` and the `gwwb_world` subfolder. Keep the files together, without replacing an existing install. No server command or extra service.
2. Without settings, the notebook starts in **Simulation · Dépôt local** (simulation · local submission). On first opening it creates five fictional missions under `%LOCALAPPDATA%/GWWB/plans/synthetic/plan.json`. An existing plan is left intact. To complete an older four-mission plan, copy only the map 16 line of [`plan.example.json`](../tools/py4gw/WorldBuilder/plan.example.json).
3. Choose **Libres** (free), filter on map **16** for trajectories or **14** for dialogues, then click **Réserver** (reserve). A reservation stays assigned until it is released or submitted. Refresh to pick up changes from other computers. The map name comes from the host catalogue when available. Only the number is kept.
4. Choose **Mes visites** (my visits), then **Démarrer** (start). Let several samples go by, for example to follow the two simulated enemies of map 16. Reads happen about every 500 ms. Without an observation, cancel, then release the reservation if needed.
5. **Terminer et déposer** first keeps the file on the computer, then tries to submit it to the plan folder. On failure, check the disk, the reservation and the folder's availability, then choose **Réessayer** (retry). This also works after a restart if the local copy was saved.
6. After the first submission, choose **Atlas hors ligne** under **Actualiser** (refresh), once the notebook is available. Open in a browser the file shown under `%LOCALAPPDATA%/GWWB/visits/<source>/<path fingerprint>/Atlas.html`. Generate it again to include the latest submissions. It replaces the previous HTML at that destination. The file contains the observations and local labels. Keep it private.
7. Choose the map and the visit in the atlas. Scroll the replay, show trajectories and switch between 2D and 3D. On the map, the arrow keys move the view, **+** and **−** zoom, **R** recentres. The plan bar counts submissions. Real coverage remains to be examined.

## Private configuration

No settings file is needed for local simulation. Optional settings are in `%LOCALAPPDATA%/GWWB/settings.json`. They are read when the widget is enabled. Finish the visit before any change. For a team simulation, give an **existing** folder, for example a team drive mounted directly from the server.

```json
{"source":"synthetic","team_folder":"Z:/GWWB/Essai"}
```

Use `null` for an individual plan. The individual folder is `%LOCALAPPDATA%/GWWB/plans/<source>`. In shared mode, all participants use the same folder containing `plan.json`. The coordinator can start from `plan.example.json`. Do not put `settings.json`, `owner.key` or the computer's private tree in the team folder.

The source value `py4gw-reforged` is reserved for the explicitly authorised scope, after review of data and permissions. Provide a separately validated plan. Connected mode creates no real plan by default. It requires the expected map and refuses unavailable data. No automatic action in the game.

Example for the individual pilot with a plan in `%LOCALAPPDATA%/GWWB/plans/py4gw-reforged/plan.json`.

```json
{"source":"py4gw-reforged","team_folder":null,"quest_ids":[]}
```

The notebook leaves players out. In an NPC visit it records non-player allies (1), neutrals (2) and the group shared by NPCs and minipets (6), even without a quest or dialogue. Group 6 can include minipets. Enemies (3) have their own visit. The counter shows the presences kept at the last sample. A question mark marks an unavailable list. Older visits cannot rebuild the presences that were left out. The profile keeps professions and level at first sight, then their changes at periodic or triggered checks.

**Names** · Visits keep only simple numeric references into the text table. Compound names and ambiguous sources stay unknown. To look up local labels in the log, add `"local_names": true` to the Reforged settings. Generate the atlas on the same computer before closing the notebook. The cache holds at most 32 named visits per session and 4,096 references per visit. A contradictory label is hidden. Keep the HTML private. A new generation after a restart may show only the numbers.

**Equipment** · The nine slots can be read from a compatible model table. The version examined declares 19-byte items on the Python side and 16-byte items on the native side. The notebook leaves this table out. It checks both hands separately through PyItem when the data is available. Only confirmed model numbers are kept. A missing value does not mean the slot is empty.

**Conditions** · Bleeding is a direct state. For blindness, burning, disease, dazed, weakness and cracked armor, the notebook looks for the skills in the party's effects. Only a positive match confirms the state. The log separates visual hints from an attested condition. Hint 29 is shared by weakness and cracked armor. NPCs outside the party can stay fully unknown for these six conditions.

The visit counters show the distinct name references, the slots filled at least once and the conditions that received evidence. They do not measure map coverage. Upgrade the readers before the pilot: older versions refuse the new condition evidence.

Reading actions requires a `PyAgentEvents` queue that is already active, and the `PySystem` clock. GWWB never empties this queue. An action involves only stable local references. Another reader, saturation, a passing entity or a late event can leave gaps. The counter does not measure losses. Dialogue openings prove no choice.

## Quests and dialogues

Example of fictional settings to show the two optional keys. In simulation the scenario supplies its own quests and labels. Only the Reforged source uses these two options.

```json
{
  "source": "synthetic",
  "team_folder": null,
  "quest_ids": [4, 5],
  "dialogue_catalog": [
    {"id": 9, "text": "Le passage est ouvert.", "choices": [{"id": 17, "text": "Entrer"}]}
  ]
}
```

- **Quests** · Without `quest_ids`, no quest is read. For the configured numbers only, the notebook gives `completed` if the end is attested, `active` if the quest is selected and not finished, and `unknown` otherwise. An unavailable source can give `null`. No selection does not prove the `absent` state. The plan's context and difficulty stay declarative.
- **Dialogues** · The Reforged visit keeps the confirmed dialogue reference and the numbers of the choices observed. Host messages, conversations and labels are excluded. A change during the read can leave the dialogue unknown. The selection stays `null` without evidence. Two successive screens do not prove a choice.
- **Catalogue** · Provide only authorised or fictional labels. The atlas links each choice to its dialogue number. It fills a display copy without changing the visits or adding choices absent from the observations. An unknown text can stay `null`. Identifiers are positive and unique within each list.

## Organising the plan

- `map_id` is the map number. `category` is `npc` for NPCs, `gadget` for interactive objects, `dialogue` for a confirmed dialogue or `enemy` for non-player enemies. The plan stays at version 1. Enriched visits use version 4. For other missions, a short finished visit uses version 2 and a segmented or interrupted visit version 3. Older ones stay readable.
- `context` separates planned conditions and `slot` allows a deliberate repeat. These three integers are positive. For a second independent observation, add another visit number. Never reassign an old quadruple to another mission.
- The `synthetic` and `py4gw-reforged` folders separate results under the plan root. A `<map>-<category>-<context>-<visit>.json` file is one submission. `.claim` files hold a reservation fingerprint and `.lock` files serve concurrent access. Each new reservation has its own generation. Upgrade all computers together: older readers do not know this marker. A damaged mission is set apart at refresh. The map number alone does not define a duplicate.
- Use direct file sharing between trusted computers, with access rights managed on the server, locks and atomic publication. A folder with delayed sync is not enough. The script provides no HTTP server. Check the guarantees of the chosen server before team use.

## Local map backgrounds

The notebook follows the approach of [GWSMController](https://github.com/Jonathan-Greve/GWSMController) by Jonathan Bjørn Greve. It overlays observations on existing backgrounds from [GuildWarsMapBrowser](https://github.com/Jonathan-Greve/GuildWarsMapBrowser) by the same author. The export reading code is independent. No game file, model, texture or upstream program is shipped. Use only local files that you supplied and are allowed to use. The resulting atlas includes the imported backgrounds and must stay private.

The **Atlas hors ligne** button looks for a private folder `%LOCALAPPDATA%/GWWB/maps/<source>`. For example, for the simulation, create `maps/synthetic` only if backgrounds are available. The command line accepts the same folder with `--maps <folder>`. Without a folder, the atlas uses a grid. A map without a mapping stays on the grid. A declared file that is missing or invalid blocks generation and keeps the last HTML.

In the backgrounds folder, `index.json` explicitly maps plan identifiers to GWMB file numbers. Fictional example with three independent variants.

```json
{
  "version": 1,
  "maps": [
    {"map_id": 12, "filehash": 987654},
    {"map_id": 13, "filehash": 91, "png": true, "z_sign": -1},
    {"map_id": 14, "filehash": 92, "terrain": false, "png": true, "bounds": [-800, -400, 600, 700]}
  ]
}
```

- Map 12, terrain only in `map_987654.json`. The vertices and triangles supplied serve both views. The `maps` folder generated by the demo contains this variant.
- Map 13, terrain in `map_91.json` and an orthographic view in `map_texture_0x5B.png`. In 2D the PNG takes priority. Use the top view, without perspective. The file `atlas_91.png` contains textures and is not suitable. The optional `z_sign` setting defaults to 1. Choose −1 only if known landmarks confirm that the visit's altitudes are inverted relative to the terrain.
- Map 14, image only in `map_texture_0x5C.png`. The bounds give left, bottom, right and top in visit coordinates. They are required for an image alone, and replace the estimated framing when a terrain comes with the image. To check the alignment, compare several non-aligned landmarks, especially at the edges. A file number proves no match with the map number.

**Tracer** (draw) turns on drawing in 2D. Each click adds a vertex. With the keyboard, move the background with the arrow keys and confirm the centre with Enter. The curved arrow removes the last point. Finish with Escape or **Terminer** (finish). In **Exporter** (export), save the **Tracés manuels** (manual drawings) before closing. **Recharger des tracés** (reload drawings) accepts a file of the same source, with the same maps and background fingerprints. The export in X and Y units contains no image. The drawing's plane is the filter chosen at the first point. Drawings stay separate from observations.

Version 2 of the drawings also checks the framing, the altitude direction and the axes. Keep older files without calibration with their original atlas. An incompatible import requires reviewing the landmarks before drawing the line again. Moving and zooming the view do not change the alignment.

## Interpreting and exporting

Positions are point samples and keep the source's units. An unknown altitude or plane is not zero. Agent positions are never used to make a terrain. A first observation does not prove a spawn, and a disappearance does not prove a death. Groups, routes and possible quest effects stay hypotheses.

In **Dialogues**, a sequence of screens with an unknown choice can receive a manual hypothesis. The analysis export records it in `manual_branches` with the fingerprint and the two moments involved. This hypothesis changes neither the observed choices nor the visit. Keep it by exporting before closing the tab.

**Exporter** offers the analysis with its evidence and the missing missions as JSON. To prepare an extra preview of static placements, run these commands from the folder containing `GWWB.py`. Adapt the paths to synthetic inputs that were already reviewed.

```powershell
$plan = Join-Path $env:LOCALAPPDATA 'GWWB/plans/synthetic'
python -B -m gwwb_world.atlas $plan "$env:LOCALAPPDATA/GWWB/Atlas.html"
python -B -m gwwb_world.atlas $plan "$env:LOCALAPPDATA/GWWB/Revue.html" --review .\revue.json --baseline .\reference.json
```

The first command is enough for replay. The second requires an approved structured review covering one map, one context and one target revision. `--baseline` is optional and compares the subset supplied. The review model is described by `gwwb_world/kryta_export.py`. The atlas offers the exclusions report and, if available, `agents.json`. Only reviewed synthetic placements with compatible metadata can be kept. Behaviours, dialogues and quest conditions are not exported to the target. No deployment, upload or server test.

For an authorised Reforged plan, the replay command accepts `--source py4gw-reforged` and `--catalog .\catalogue.json`. That file contains the `dialogue_catalog` list only. Do not provide the full settings file.

## Coverage and reviews in the atlas

In **Couverture par secteur** (coverage by sector), choose the context, category and plane. The 25-sector grid counts the cells that contain at least one observed entity point. Empty cells remain to be examined. Reachable area and visibility stay unknown. Use the arrow keys in the grid, then **Voir la preuve** (see the evidence). **Exporter ces secteurs** (export these sectors) keeps the bounds, the filter and the references. Points without a plane are set apart.

In simulations, **Donner un avis** (give a review) opens the card of a patrol, a group, a quest condition or a dialogue. Examine the evidence and any counter-examples, then choose a review. **Annuler le dernier avis** (undo the last review) restores that card's previous state and keeps the history. These reviews stay separate from dialogue hypotheses, drawings and placement decisions.

**Enregistrer tous les avis** (save all reviews) produces `avis.json`. Keep it before closing the tab. In **Exporter**, choose **Recharger les avis** (reload reviews) to resume on the same ordered set of visits and results. A divergent, truncated or reformatted history is refused. The log accepts 5,000 reviews and reserves room for their undos. No automatic transfer and no reviewer signature.

For files declared as Reforged, the reader keeps v1/v2 compatibility and validates v3 segments. The current adapter's data cannot establish that a button was chosen or that a quest is absent. Any such statement is flagged in **À vérifier** (to check) and counted in `unsupported_source_samples`. The analysis and display treat it as unknown. The original file is unchanged.

## Recording changes

v4 uses a JSON manifest and neighbouring `.gws` segments from the first visit. Keep these files together and use the same notebook version on all computers. The start of a presence holds its known card and state. After that, only changes are kept, with the card checks, timestamps and every event. Two identical impacts are never merged. A departure marks a loss of visibility. A return receives a new local reference.

The atlas log lets you compare models from one visit to another. Local numbers prove no shared identity. For a long visit, the source kit offers `python -B tools/py4gw/replay_delta.py <visit.json> --at 1500 --window 500` from the repository root. Both parameters are in milliseconds. The command returns the entities visible at the last sample and the events of the window, after checking the whole visit. The end bound cannot pass the last sample.

## Recovery and limits

In v4, **Sur disque** (on disk) shows the synchronised samples. **En attente** (waiting) counts those the notebook can still lose in a sudden stop. The log is written in order in the background, with at most 32 measurements and 16 MiB waiting. On saturation or error, the visit is interrupted without submission. Let the sync finish after **Terminer**. If a sample or a write takes 500 ms or more, the notebook shows the slowest phase, the elapsed time and the processor time of the thread concerned. These local diagnostics disappear at the next visit start.

The gauge follows the current segment. The 16 MiB budget per file reserves 512 bytes for the header. At 80 %, the notebook warns that rotation is near. If the next measurement no longer fits, it closes the segment and continues automatically. A single measurement that is too large cannot be split.

In v3 and v4, keep the `.json` file and all its neighbouring `.gws` files together. A mission counts as a single submission. The reader checks the order, the session, the fingerprints and the last moment. A partial visit is still refused at submission, even after renaming. A recovered end of log stays uncertain, even if all remaining lines are readable. The older v1 and v2 formats cannot verify afterwards how a visit was closed.

Each computer keeps its own random key `owner.key`. Losing it prevents resuming its reservations. Never publish it. For an orphaned reservation, the coordinator checks that the old computer has stopped and checks the submission's content before any reassignment. No automatic expiry.

Under `%LOCALAPPDATA%/GWWB/visits/<source>/<path fingerprint>`, only one notebook instance can use a local destination at a time. After an upgrade, first reopen the original configuration to find an old queue. On Windows, case changes share the same lock. Two old queues stay separately reachable through their original paths. Keep `owner.key`, the private `.binding` files and the visits together. A mounted drive, a UNC network path and a junction can point to different recovery folders. Keep the same path convention.

| Folder | Action |
|---|---|
| `journal` | Let the notebook check the written and synchronised lines at start. On damage, it keeps the original as `.damaged` and recovers only the verified part before the fault. A context alone stays private as `.context`, with any segments. |
| `partial` | Examine interrupted or recovered visits. They are never submitted automatically. Redo the full visit to meet the objective. |
| `pending` | Check the disk and the share, then **Réessayer**. Keep the `.reservation` files with the queue. A stop after publication may require a new confirmation of the same file. An invalid file is flagged, ignored and left in place for examination. |
| `archive` | The submissions are confirmed. The local copies stay available for checking. |
| `conflicts` | The reservation or the submission changed. Compare the visits by fingerprint with the coordinator. Keep the shared version. The other missions stay reachable. |

The notebook validates each sample before writing it locally. A measurement not yet written, or being synchronised, can be lost. A loading screen, a detected break, a map or clock inconsistency during the sample, or a delay over 1.5 s interrupts the visit. On a disk error, retry the save before closing. No empty recording closes a mission. Absences and invisible losses stay unknown.

In the atlas, **Exporter** then **Qualité des visites** (visit quality) produces `qualite.json` for the submitted visits. To examine a single visit, including a partial one, open a terminal in the folder of `GWWB.py` and run `python -B -m gwwb_world.quality <file.json>`. The report gives the SHA-256, the empty samples, the unknown data, identical timestamps and intervals over 3 seconds. Losses at the source stay `null`. A suspicious interval does not give the number of missing measurements.

For the offline check in the GWWB repository, use `cargo run --locked --offline -- visit <path-to-file.json>`. The reader checks the structure and computes a fingerprint. It does not authenticate the author.
