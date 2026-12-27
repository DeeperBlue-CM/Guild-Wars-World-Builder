# Development guide

How to change GWWB without breaking what it protects. Read [how it works](how-it-works.md) first. What to work on, and what to leave alone, is in [CONTRIBUTING](../CONTRIBUTING.md).

## Your environment

| Tool | Version | Needed for |
| --- | --- | --- |
| Python | 3.13 or 3.14, no extra packages | Widget, tools, tests |
| Rust | 1.89 or newer, with rustfmt and Clippy | The second reader |
| PowerShell 7, Node.js, Playwright, Microsoft Edge | Windows only, optional | Browser checks |
| The game and Py4GW Reforged | Optional | Trying the widget for real |

Py4GW runs a **32-bit Python 3.13**. Code in the widget must work there: standard library only, and careful with memory.

Run commands from the repository root. Generated files go to `.local/`, which Git ignores.

## Look at real output first

```sh
python -B tools/py4gw/world_demo.py
```

It prints the path of a manifest. Use that path with each reader:

```sh
python -B tools/py4gw/session_report.py PATH
cargo run --locked --offline -- session PATH
python -B tools/py4gw/coverage_map.py PATH
```

The last command writes a page to `.local/coverage/`. You have now followed a recording from the recorder to a map, without the game.

## The test loop

Run one file while you work:

```sh
python -B -m unittest discover -s tests/py4gw -p "test_world_session.py"
```

| You change | Start with these tests |
| --- | --- |
| Recording, spans, saving | `test_world_session.py` |
| Reading the game | `test_world_reforged.py` |
| The window | `test_world_view.py`, `test_world_app.py` |
| The format or a reader | `test_world_cross_reader.py`, then `cargo test` |
| Coverage | `test_exploration.py`, `test_world_coverage.py`, `test_world_overlay.py` |
| Decor, festival, clock, quests | `test_world_decor.py`, `test_event_calendar.py`, `test_world_clock.py`, `test_world_progress.py` |
| Sharing | `test_world_share.py`, `test_collect_shared.py` |
| Dataset | `python -B -m unittest discover -s tests/dataset` |
| The replay atlas | `test_atlas.py`, and the browser checks in `tests/ux/` |

Before a pull request, run everything:

```sh
cargo fmt --all -- --check
cargo clippy --workspace --all-targets --locked --offline -- -D warnings
cargo test --workspace --locked --offline
python -B -m unittest discover -s tests/py4gw
python -B -m unittest discover -s tests/dataset
```

On Windows, one command does this and the browser checks too:

```powershell
pwsh -NoProfile -File ./tools/check.ps1 -Atlas -UX
```

There is no automatic check on GitHub yet. Write in the pull request what you ran.

## Writing a good test

- **Invent the data.** Never copy a value from a real recording. Test worlds have names such as `SYN-WORLD-01`; use a new name for a new world.
- **See it fail first.** Run the test without your change. A test that passes both ways proves nothing.
- **Test the bad cases:** missing value, damaged file, full disk, interruption in the middle, two events at the same time.
- **Never touch real folders.** Use a temporary folder as the GWWB home.
- **Do not loosen a test to make it pass.** If the expectation was wrong, explain why in the pull request.

A test that imitates Py4GW shows that we use its functions as they are declared. It does not show that the game behaves that way. Say so when you report.

## Rules by area

### Reading the game

- Only read. Add no second way to reach the game: Py4GW is the only one.
- The read runs on the game's thread. Measure its cost, and do not touch the disk there.
- Drop other players before keeping anything.
- When a value cannot be read, keep `None`. Do not guess and do not reuse the last value.
- Host functions change between versions. Test for a missing function, and record the gap in [host capabilities](host-capabilities.md).

### File formats

Old recordings cannot be made again, so formats change slowly.

1. Prefer a new side file to a change of the session format. Decor, clock and quest log were added that way.
2. Write a decision record: the problem, the options, the choice, and what happens to old files.
3. Use a new version number. A reader refuses what it does not know.
4. Change the Python and the Rust reader together, with valid and damaged examples.

### The window

- Show an unknown value as a dash, never as 0.
- Do not use color alone. States have a text marker such as `[REC]` or `[!]`.
- An error says what happened and what to do next.
- Write in plain English. No paths or technical words in the main view.
- Check a narrow window, the keyboard, and the empty, loading and error states.

### Offline tools and pages

- Standard library only for Python. Pages work without a network.
- The same input gives the same output.
- Printed reports hold counts, not names, coordinates or paths.
- Say how much evidence is behind a result, and what could not be judged.

### Sharing and privacy

- Off by default. If a recording would contain more than people agreed to, ask them again.
- Treat a received file as hostile: check its size, name and content, and follow no links.

## Decision records

Decisions that are hard to undo live in [`docs/adr/`](adr/). Read the one for your area before you propose something different: the other options and their problems are often there already. A new record needs the context, the options, the choice, its consequences and what is still unproven. Numbers up to 0013 are taken.

## Trying it in the game

This is optional. Py4GW is a third-party tool and can put your game account at risk: read the [tester guide](tester-guide.md) first.

Build the package, check its digest, then install it as the tester guide says:

```sh
python -B tools/py4gw/package_widget.py
```

Follow the [field test](field-test-world-recorder.md) and report counts and messages only. After an update, compare the **Widget build** line in **Details** with the build you installed.

## Your pull request

Use this list as the description:

```text
What changes for the user or the developer:
Why:
Tests added, and seen failing without the change:
Commands run, and their result:
Not checked:
Files or formats that change on disk: none / which
```

Before you push, look at `git diff --staged` for keys, names, paths of your computer, recordings and generated pages. Check that `git log -1 --format="%ae %ce"` shows your GitHub noreply address.

## When something goes wrong

| Problem | Try |
| --- | --- |
| Cargo cannot find a dependency | `cargo fetch --locked` once, with a network connection |
| The Python tests skip the second reader | Install Rust, so that `cargo` is found |
| The widget shows `[SIM]` in the game | **Details → Simulation mode** may be on, or the host lacks a function. **Details** names it |
| The widget still behaves as before an update | Disable and enable it while nothing records |
| A recording is refused | Keep the original. Work on a copy, and keep the manifest with all its segments |

More known problems are in the [engineering handoff](engineering-handoff.md#problems-encountered-and-next-checks).
