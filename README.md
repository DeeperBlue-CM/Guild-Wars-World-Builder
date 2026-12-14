# Guild Wars World Builder

GWWB records observations for a map visit and replays them in a local, interactive atlas. Use it to compare an NPC’s last known equipment, inspect a condition change, or trace an action back to the observation that recorded it.

**Experimental preview.** A limited Py4GW Reforged pilot recorded NPC and enemy visits on two maps. The current recorder captures one category per visit. Full sessions, an English interface and shared exploration masks are planned. The repository includes no game client, launcher, native Py4GW libraries, maps, or player recordings.

## Continue development

| Read | Use it to |
| --- | --- |
| [Developer entry point](CLAUDE.md) | Set up a fresh checkout and choose the first task without prior chat history. |
| [Engineering handoff](docs/engineering-handoff.md) | Follow the source, review pilot results and troubleshoot capture or replay. |
| [Product roadmap](docs/roadmap.md) | Plan unified recording, the English interface and collaborative cartography. |
| [Session dataset proposal](docs/session-datasets.md) | Design repeated-run analysis and learning from demonstrations in simulation. |

## Try the atlas

From the repository root with Python 3.13 or 3.14, run

```sh
python -B tools/py4gw/rich_demo.py
```

Open the printed `Atlas.html` path in your browser. The demo runs locally without a game connection or server. The interface and widget guides are in French.

1. Select map **16**, then **Journal**.
2. Choose **Conditions · variations** or **Équipement · variations** to step through changes.
3. Press **/** to search. Select an observation to inspect the NPC’s profile and the previous recorded value.

An unknown value does not establish that an item was removed or that a condition ended. The first sighting of an NPC need not be its spawn time.

## Components

| Component | Purpose |
| --- | --- |
| [Python widget](tools/py4gw/WorldBuilder/README.md) | Plan visits, record observations, and build an offline atlas. Without settings it opens in simulation. |
| [Pilot tools](tools/py4gw/PILOTE.md) | Prepare a plan and diagnose local recordings. |
| [Rust kit](tools/kit/) | Validate visits, replay synthetic data, and check the offline test plan. |
| [Tests](tests/) | Exercise recording, recovery, replay, and the HTML interfaces on synthetic fixtures. |

## Development

See the [verification guide](docs/brief/verification.md) for setup, local checks and packaging. For a first demo, Python alone is sufficient.

Keep generated atlases, settings, owner keys and recordings private. The HTML export can embed local labels, observations and any map layers you supply. Share only material you have permission to distribute.

## Credits

The map workflow draws on [GWSMController](https://github.com/Jonathan-Greve/GWSMController) and reads local exports from [GuildWarsMapBrowser](https://github.com/Jonathan-Greve/GuildWarsMapBrowser), both by Jonathan Bjørn Greve. Py4GW Reforged is an external host. This is an independent community project.
