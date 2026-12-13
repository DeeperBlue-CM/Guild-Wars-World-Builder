# Offline verification

Use Python 3.13 or 3.14 and Rust 1.89 or newer. From the repository root, populate Cargo’s local cache once with `cargo fetch --locked` if dependencies are missing. Then run

```sh
cargo test --workspace --locked --offline
cargo run --locked --offline -- check
python -B -m unittest discover -s tests/py4gw
python -B tools/py4gw/rich_demo.py
```

The test suite includes checks that call Cargo from Python. The demo prints the path to an HTML file under `.local/`. Open it and inspect map 16. The neighboring `synthetic` folder contains the visit manifests and their segments. Pass a visit JSON path to `cargo run --locked --offline -- visit PATH` to validate it. Keep the segment files alongside the manifest.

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
