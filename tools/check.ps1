# Run the Rust and synthetic script checks from anywhere, with optional UX validation.
param([switch]$UX, [switch]$Atlas)
$ErrorActionPreference = 'Stop'
Push-Location "$PSScriptRoot/.."
try {
    cargo fmt --all -- --check
    if ($LASTEXITCODE) { throw 'Formatting failed' }
    cargo clippy --workspace --all-targets --locked --offline -- -D warnings
    if ($LASTEXITCODE) { throw 'Clippy failed' }
    cargo test --workspace --locked --offline
    if ($LASTEXITCODE) { throw 'Tests failed' }
    cargo run -p gwwb-kit --locked --offline -- check
    if ($LASTEXITCODE) { throw 'Backlog validation failed' }
    python -B -m unittest discover -s tests/py4gw -v
    if ($LASTEXITCODE) { throw 'Synthetic script or offline replay failed' }
    python -B -m unittest discover -s tests/dataset -v
    if ($LASTEXITCODE) { throw 'Dataset prototype checks failed' }
    if ($Atlas) {
        python -B tools/py4gw/package_widget.py
        if ($LASTEXITCODE) { throw 'Cannot build widget ZIP' }
        python -B tools/py4gw/package_pilot.py
        if ($LASTEXITCODE) { throw 'Cannot build pilot kit' }
        $demo = @(python -B tools/py4gw/atlas_demo.py)
        if ($LASTEXITCODE -or !$demo.Count) { throw 'Cannot build synthetic atlas' }
        $demo
        $folder = Split-Path -Parent $demo[0]
        Get-ChildItem -LiteralPath (Join-Path $folder 'synthetic') -Filter '*.json' -File | ForEach-Object {
            cargo run -q --locked --offline -- visit $_.FullName
            if ($LASTEXITCODE) { throw 'Invalid demo visit' }
        }
        node tests/ux/atlas.cjs $demo[0] $folder
        if ($LASTEXITCODE) { throw 'Atlas browser test failed' }
        node tests/ux/review.cjs $demo[0]
        if ($LASTEXITCODE) { throw 'Review browser test failed' }
        $replay = @(python -B tools/py4gw/enriched_atlas.py)
        if ($LASTEXITCODE -or !$replay.Count) { throw 'Cannot build synthetic replay' }
        $replay
        node tests/ux/enriched.cjs $replay[0]
        if ($LASTEXITCODE) { throw 'Enriched replay browser test failed' }
        $rich = @(python -B tools/py4gw/rich_demo.py)
        if ($LASTEXITCODE -or !$rich.Count) { throw 'Cannot record rich visits' }
        $rich
        $richFolder = Split-Path -Parent $rich[0]
        Get-ChildItem -LiteralPath (Join-Path $richFolder 'synthetic') -Filter '*.json' -File | ForEach-Object {
            cargo run -q --locked --offline -- visit $_.FullName
            if ($LASTEXITCODE) { throw 'Invalid rich demo visit' }
        }
        node tests/ux/rich.cjs $rich[0] $richFolder
        if ($LASTEXITCODE) { throw 'Rich visit browser test failed' }
        node tests/ux/reforged.cjs $rich[0]
        if ($LASTEXITCODE) { throw 'Reforged profile browser test failed' }
        node tests/ux/coverage.cjs
        if ($LASTEXITCODE) { throw 'Coverage map browser test failed' }
    }
    if ($UX) { & "$PSScriptRoot/ux.ps1" }
} finally {
    Pop-Location
}
