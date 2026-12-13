# Generate and replay only the built-in synthetic scenario.
$ErrorActionPreference = 'Stop'
Push-Location "$PSScriptRoot/.."
try {
    python -B tools/py4gw/gwwb.py
    if ($LASTEXITCODE) { throw 'Synthetic export failed. Existing files are preserved.' }
    cargo run -p gwwb-kit --quiet --locked --offline -- replay .local/gwwb/SYN-PY4GW-01-v1.jsonl
    if ($LASTEXITCODE) { throw 'Synthetic replay failed.' }
} finally {
    Pop-Location
}
