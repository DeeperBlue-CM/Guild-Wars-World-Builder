# Guild Wars World Builder

GWWB records what a Guild Wars client shows around the player and replays it offline. One **Start Recording** captures the local character, party, NPCs, enemies, summons and objects together, across map changes, and keeps unknown values unknown. An offline atlas and coverage map show the evidence.

**Experimental preview.** The World Recorder (`gwwb-session` v1) passes its synthetic tests and two independent readers, Python and Rust, agree on valid and damaged sessions. Owner recordings on more than ten maps, including festival outposts, saved complete sessions; incomplete host reads are now skipped ([ADR 0005](docs/adr/0005-incomplete-host-reads.md)). A first **tester preview** is being prepared: see below. The full field test is still in progress. An earlier Py4GW Reforged pilot recorded NPC and enemy visits on two maps with the legacy one-category notebook, which remains available. The repository includes no game client, launcher, native Py4GW libraries, maps, or player recordings.

**New here?** Read the [project status](docs/project-status.md): what is done, what is being built and what comes next. [How it works](docs/how-it-works.md) explains the parts. To take part, read [CONTRIBUTING](CONTRIBUTING.md) and the [development guide](docs/development-guide.md).

## Tester preview

| Read | Use it to |
| --- | --- |
| [Tester guide](docs/tester-guide.md) | Install the widget, record, share recordings with the owner, update, remove and give feedback. Read the account notice first. |
| [Collecting tester recordings](docs/owner-collection.md) | Set up per-tester shared folders and collect recordings with `tools/py4gw/collect_shared.py`. |
| [ADR 0006](docs/adr/0006-shared-folder-contributions.md) | See what sharing copies, when, and how a tester pauses or withdraws. |
| [Release notes](docs/releases/tester-preview-1.md) | Check the package hash and widget build id before installing. |

## Continue development

| Read | Use it to |
| --- | --- |
| [Developer entry point](CLAUDE.md) | Set up a fresh checkout and choose the first task without prior chat history. |
| [Engineering handoff](docs/engineering-handoff.md) | Follow the source, review pilot results and troubleshoot capture or replay. |
| [Product roadmap](docs/roadmap.md) | Plan unified recording, the English interface and collaborative cartography. |
| [Session format](docs/world-session.md) and [ADR 0001](docs/adr/0001-unified-world-session.md) | Read or write World Recorder sessions. |
| [ADR 0002](docs/adr/0002-map-decor-and-seasonal-context.md) | Keep map decor and festival observations apart from the regular population. |
| [ADR 0007](docs/adr/0007-quest-and-story-progress.md) | Keep the player's quest log and mission progress beside each recording, to learn which quests change a map. |
| [Host capabilities](docs/host-capabilities.md) | See what Py4GW Reforged exposes, what GWWB records and what stays unknown. |
| [Field test](docs/field-test-world-recorder.md) | Run the first in-game check of the World Recorder. |
| [Session dataset proposal](docs/session-datasets.md) and [D1 prototype](docs/dataset-d1.md) | Design repeated-run analysis and learning from demonstrations in simulation. |

## Try a recording without the game

```sh
python -B tools/py4gw/world_demo.py
python -B tools/py4gw/coverage_map.py <printed manifest path>
```

The first command records the synthetic SYN-WORLD-01 session. The second writes a coverage summary and an offline HTML map under `.local/coverage/`. Without a reachable-area mask the map says **Coverage unknown** instead of inventing a percentage. In game, **Coverage Map** builds the same page from your saved recordings and opens it in your browser. **Map layer: On** paints the areas you walked, your compass range and what is new in the current recording directly on the game's mission map (U), through Py4GW's own overlay ([ADR 0004](docs/adr/0004-in-game-map-layer.md)).

`python -B tools/py4gw/population_report.py` groups your local recordings by place and season. A festival variant, for example a Wintersday outpost, is reported beside the regular place and kept out of its regular population. A regular map visited during a festival window, near a window start or end, or at an unknown time is kept out of it too ([ADR 0003](docs/adr/0003-calendar-context.md)). The JSON it writes holds game ids and stays on your computer. The terminal shows counts only. Tracks are not individuals: the report also gives a lower bound, the most agents of each model seen together.

`python -B tools/py4gw/session_audit.py` checks the quality of your local recordings without changing them: cadence, empty or incomplete samples, likely track fragments, unknown fields and decor readings. It prints counts and field names only ([ADR 0005](docs/adr/0005-incomplete-host-reads.md)). Add `--contributions` to check tester recordings gathered by `collect_shared.py`.

## Try the atlas

From the repository root with Python 3.13 or 3.14, run

```sh
python -B tools/py4gw/rich_demo.py
```

Open the printed `Atlas.html` path in your browser. The demo runs locally without a game connection or server. The atlas interface is in French; the [legacy notebook guide](docs/legacy-visit-notebook.md) is in English.

1. Select map **16**, then **Journal**.
2. Choose **Conditions · variations** or **Équipement · variations** to step through changes.
3. Press **/** to search. Select an observation to inspect the NPC’s profile and the previous recorded value.

An unknown value does not establish that an item was removed or that a condition ended. The first sighting of an NPC need not be its spawn time.

## Components

| Component | Purpose |
| --- | --- |
| [Python widget](tools/py4gw/WorldBuilder/README.md) | **GWWB — World Recorder** inside Py4GW Reforged: Start Recording, Stop & Save. The legacy visit notebook opens from Details. |
| [Exploration mask](docs/exploration-mask.md) | Per-floor traversed, potentially visible and observed cells; offline merge and withdrawal of coverage summaries. |
| [Dataset prototype](tools/dataset/) | Deterministic, offline episode extraction from saved sessions, independent of the recorder. |
| [Pilot tools](tools/py4gw/PILOTE.md) | Prepare a plan and diagnose local recordings. |
| [Rust kit](tools/kit/) | Validate visits and world sessions independently, replay synthetic data, and check the offline test plan. |
| [Tests](tests/) | Exercise recording, recovery, replay, and the HTML interfaces on synthetic fixtures. |

## Development

See the [verification guide](docs/brief/verification.md) for setup, local checks and packaging. For a first demo, Python alone is sufficient.

Keep generated atlases, coverage maps, settings, owner keys and recordings private. The HTML export can embed local labels, observations and any map layers you supply. Share only material you have permission to distribute.

## License and credits

GWWB is released under the [MIT License](LICENSE). [NOTICE.md](NOTICE.md) lists what it refers to and does not include. Guild Wars is a trademark of NCSOFT Corporation and ArenaNet, LLC; this project is not affiliated with them.

The map workflow draws on [GWSMController](https://github.com/Jonathan-Greve/GWSMController) and reads local exports from [GuildWarsMapBrowser](https://github.com/Jonathan-Greve/GuildWarsMapBrowser), both by Jonathan Bjørn Greve. Py4GW Reforged is an external host. This is an independent community project.
