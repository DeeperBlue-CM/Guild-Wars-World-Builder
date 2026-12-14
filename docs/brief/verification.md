# Offline verification

Use Python 3.13 or 3.14 and Rust 1.89 or newer. From the repository root, populate Cargo’s local cache once with `cargo fetch --locked` if dependencies are missing. Then run

```sh
cargo test --workspace --locked --offline
cargo run --locked --offline -- check
python -B -m unittest discover -s tests/py4gw
python -B -m unittest discover -s tests/dataset
python -B tools/py4gw/rich_demo.py
```

The test suite includes checks that call Cargo from Python. The demo prints the path to an HTML file under `.local/`. Open it and inspect map 16. The neighboring `synthetic` folder contains the visit manifests and their segments. Pass a visit JSON path to `cargo run --locked --offline -- visit PATH` to validate it. Keep the segment files alongside the manifest.

## World Recorder sessions

```sh
python -B tools/py4gw/world_demo.py
python -B tools/py4gw/session_report.py <printed manifest path>
cargo run --locked --offline -- session <printed manifest path>
python -B tools/py4gw/coverage_map.py <printed manifest path>
python -B tools/py4gw/benchmark_world.py --agents 60 150 --rates 2 10 --seconds 20
```

The demo records SYN-WORLD-01 into `.local/world-demo` without a game. The report prints aggregate counts only. The Rust `session` command is an independent reader; add `--allow-partial` for an incomplete recording. The coverage map writes a summary and an HTML page under `.local/coverage/`. The benchmark measures GWWB's own cost per sample; see [benchmarks](../benchmarks.md) for how to read it. To check the view against the host's declared PyImGui functions, set `GWWB_PYIMGUI_STUBS` to the host's `stubs/PyImGui.pyi` before running the tests.

## Windows browser checks

With PowerShell 7, Node.js, the Playwright module available to Node, Microsoft Edge, rustfmt and Clippy installed, run

```powershell
pwsh -NoProfile -File ./tools/check.ps1 -Atlas -UX
```

The checks build the packages, validate the synthetic visits and exercise the offline atlas, replay, review and inspector views. No game session is required.

## Build the Python packages

```sh
python -B tools/py4gw/package_widget.py
python -B tools/py4gw/package_pilot.py
```

Each command prints a local ZIP path and SHA-256 digest. These packages contain the widget or the widget and pilot utilities. They do not install or activate the external host.

## Interpreting a visit

- Profile revisions record changes to fields such as equipment. A cached profile can be older than the latest position sample.
- The journal records observations, events and gaps. An entity leaving observation does not establish death.
- A missing segment breaks the replay chain. Keep the original journal and inspect a copy before recovery.
- Test backup and restore on a directory that is no longer being written to. Do not commit generated files.
