# Run from the repository root in PowerShell 7.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot/..
$cli = (Get-Command playwright-cli -ErrorAction SilentlyContinue).Source
$session = "-s=gwwb-$PID"
New-Item .local -ItemType Directory -Force | Out-Null
$html = Get-Content tests/ux/inspector.html -Raw -Encoding utf8
$code = Get-Content tests/ux/check.js -Raw -Encoding utf8
$fixture = $code.Replace('__FIXTURE__', (ConvertTo-Json -InputObject $html -Compress))
if (!$cli) {
    # Reuse the Playwright module used by the atlas, with the same assertions.
    $path = ".local/ux-$PID.cjs"
    "module.exports = $fixture" | Set-Content $path -Encoding utf8NoBOM
    & node tests/ux/inspector.cjs $path
    if ($LASTEXITCODE) { throw 'UX checks failed' }
    return
}
$path = ".local/ux-$PID.js"
$fixture | Set-Content $path -Encoding utf8NoBOM
try {
    & $cli $session open about:blank --browser=msedge
    if ($LASTEXITCODE) { throw 'Browser start failed' }
    $result = & $cli $session run-code "--filename=$path"
    if ($LASTEXITCODE -or ($result -match '^### Error') -or -not ($result -match '^"GWWB_UX_OK"$')) {
        $result | Select-Object -First 10
        throw 'UX checks failed'
    }
    'GWWB_UX_OK'
} finally {
    & $cli $session close
}
