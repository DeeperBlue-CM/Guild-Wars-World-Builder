# Contributing to GWWB

Welcome. Four pages are enough to begin:

| Page | It answers |
| --- | --- |
| [Project status](docs/project-status.md) | What is done, what is being built, what is planned? |
| [How it works](docs/how-it-works.md) | What does GWWB do, and how do its parts fit together? |
| [Development guide](docs/development-guide.md) | How do I change, test and propose something? |
| This page | What can I work on, what should I leave alone, and which rules never change? |

## Set up

You need Git, Python 3.13 or 3.14, and Rust 1.89 or newer. You do **not** need the game: everything below runs on invented data.

```sh
git clone https://github.com/DeeperBlue-CM/Guild-Wars-World-Builder.git
cd Guild-Wars-World-Builder
cargo fetch --locked
python -B tools/py4gw/world_demo.py
python -B tools/py4gw/rich_demo.py
```

The first demo makes a small recording. The second prints the path of an `Atlas.html`: open it in your browser and choose map 16.

Run the tests before you change anything, so that you know what a good result looks like:

```sh
cargo test --workspace --locked --offline
python -B -m unittest discover -s tests/py4gw
python -B -m unittest discover -s tests/dataset
```

The Windows browser checks and package builds are in the [verification guide](docs/brief/verification.md).

## Find your way

| You want to | Look at |
| --- | --- |
| See each step of a recording in the source | The [engineering handoff](docs/engineering-handoff.md) |
| Read or write a recording | [Session format](docs/world-session.md) |
| Know what the game host can tell us | [Host capabilities](docs/host-capabilities.md) |
| Know why something is the way it is | The [decision records](docs/adr/) |

| Folder | Content |
| --- | --- |
| `tools/py4gw/WorldBuilder/` | The widget |
| `tools/py4gw/` | Demos, reports, packaging |
| `tools/dataset/` | Offline analysis |
| `tools/kit/` | Rust reader and checks |
| `tests/` | Tests, all on invented data |

## Where to help

A large change to the recorder, sharing and dataset tools is not on `main` yet. Work on those files now would collide with it. These subjects are free:

| Task | Files | Done when |
| --- | --- | --- |
| **Translate the replay atlas into English.** Good first task: it is visible, and needs no game. | `tools/py4gw/WorldBuilder/gwwb_world/atlas_ui/`, `tools/py4gw/enriched_atlas.html` | No French text is left in the pages, and the browser checks look for the English text |
| **Teach the Rust kit to check the files beside a recording.** Today it checks the recording only, not the decor (`gwwb-map-props`) and clock (`gwwb-span-clock`) records. | `tools/kit/` | Python and Rust accept and refuse the same examples, damaged ones included |
| **Try the setup on another computer** and tell us where these instructions fail. | This page, [verification guide](docs/brief/verification.md) | Somebody new can follow them without asking |
| **Review the design of the next steps:** compass and world map layers, joining the pieces of one NPC. | A short proposal in an issue | The options, their cost and their risk are written down |

Another idea? Open an issue first. If it touches none of the areas below, it is probably fine.

## What not to work on

**Wait until the current work is published.** Someone is already changing these files. A pull request there would have to be redone.

| Area | Why |
| --- | --- |
| `GWWB.py` and everything in `gwwb_world/`, except `atlas_ui/` | Recording, storage, sharing and the window are being rewritten in part |
| Reports, benchmarks and packaging in `tools/py4gw/`, and `tools/check.ps1` | They follow the same change |
| `tools/dataset/` | The local world base, replay page and run library are being added there |
| Most existing pages in `docs/` | They will be updated together with that code. Tell us about a mistake in an issue |
| Decision records 0008 to 0013 | These numbers are taken |

**Ask before you start.** These need a decision first.

| Area | Why |
| --- | --- |
| The `gwwb-session` format and the side files | Old recordings must stay readable, by two readers |
| What sharing sends, or its consent text | People agreed to an exact list |
| A server, an account or an upload service | Privacy, withdrawal and abuse are not settled |
| A new dependency | The widget must run inside the game's 32-bit Python with nothing to install |
| The legacy notebook | It is kept for old recordings only. New features go to the World Recorder |

**Not in this project.** Please do not propose these.

- Bots, automation or any control of the character.
- Packet capture, code injection or another way to read the game.
- Recording other players, chat or account details.
- Adding game files, extracted models or textures, or Py4GW itself to the repository.
- Code or data copied from another project without a compatible licence and a clear source.

## How we work

The [development guide](docs/development-guide.md) has the details, the tests for each area and a pull request template.

1. **Open an issue** that says what you want to change and how we will know that it works. This avoids doing the same work twice.
2. **Make a branch** from `main`, with one subject per branch.
3. **Add a test** that fails without your change. Use invented data.
4. **Open a pull request** that lists what you ran and what you did not check. Somebody other than the author reviews it.

The maintainer merges, publishes packages and decides on file formats.

## Rules that do not bend

- **Observe only.** No game control, no packet capture, no second way to attach to the game.
- **Unknown stays unknown.** Not seen is not absent. First seen is not spawned. Gone is not dead.
- **Other players are never recorded.**
- **Nothing private in Git, issues or screenshots:** no real recordings, generated maps or atlases, character or account names, keys, settings, logs or paths of your computer. Use the examples in the repository to show a problem.
- **No game files** and no third-party programs or libraries.
- **A change to a saved file format** needs a decision record, a new version, and tests that old files are still read.
- Set Git to your GitHub noreply address before your first commit. Commit addresses are public for ever.

Recording in game needs Py4GW Reforged, which can put a game account at risk. Nobody has to do it to contribute. If you want to, read the [tester guide](docs/tester-guide.md) first and keep sharing off for now.

By contributing you agree that your work is published under the [MIT License](LICENSE).
