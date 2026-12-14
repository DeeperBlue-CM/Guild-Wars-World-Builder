# GWWB developer handoff

Start here if you have no chat history. This public repository contains the recorder, offline atlas and Rust validation kit. A local pilot has recorded real visits. The next milestone is a single, understandable recording session with measurable coverage. The separate dataset project will consume the same observations.

## First hour

1. Read the [engineering handoff](docs/engineering-handoff.md) for what ran, what broke and where to debug. The field evidence applies to recorder commit `3ab4a52`.
2. Run the commands below from the repository root. Inspect **map 16 → Journal** in the synthetic HTML. Follow one local track, change the playback time and check the age of its profile.
3. Read the [product roadmap](docs/roadmap.md) and [session dataset design](docs/session-datasets.md). Both describe future work. [backlog.json](docs/backlog.json) drives the Rust offline checklist only.
4. For a first development contribution, tackle **R1**. Map the fields to the host interfaces and add a synthetic fixture that exposes what the current single-category recorder misses. Keep the existing visit readers operational. Review the proposed session contract before changing the format.

```sh
git status --short --branch
git rev-parse HEAD
cargo run --locked --offline -- focus M0-SCOPE
python -B tools/py4gw/rich_demo.py
cargo test --workspace --locked --offline
python -B -m unittest discover -s tests/py4gw
```

See [verification](docs/brief/verification.md) for prerequisites, Windows browser checks and package builds. A fresh machine may need `cargo fetch --locked` once. The demo works without the game. A passing demo does not validate Py4GW.

## Development boundaries

- Extend the existing Py4GW Reforged widget. The host already supplies game access. Keep the recording pipeline independent of rendering and use Rust for offline validation. Do not introduce a second client attachment system, sniffer or platform.
- Use synthetic fixtures in the repository. Keep game interaction and data collection for explicitly authorized owner sessions. A request to document a feature does not start its implementation.
- Distinguish observed, inferred and unknown values. Keep timestamps, source units and gaps. Never derive death from disappearance, spawn from first sighting or success from a skill animation.
- Protect private materials. Exclude credentials, host IDs, user paths, settings, owner keys, logs, traces, generated atlases, maps, datasets and third-party binaries from commits, issues and test output. Check both Git identities and the staged tree before publishing. Use the contributor's GitHub noreply address. Never reconnect an unrelated private history.
- Changes to persisted data need a versioned design with alternatives, migration, privacy and cross-reader tests. Exercise interrupted writes, stale claims, partial sessions, replay and corruption. UI work needs keyboard, narrow-window, empty, loading and error checks.
- Report the base commit, paths touched, fixture IDs, commands, results, uncertainties and next reviewer. An independent reviewer should check privacy and data semantics. The owner validates field behavior.

## Decisions still open

The sampling rate, new wire format, usable compass range, map denominator, sync service and dataset learning method are undecided. The preferred interaction is an English **Start Recording** button and a map showing where more evidence is needed. No automatic sharing, training or game control is implemented.
