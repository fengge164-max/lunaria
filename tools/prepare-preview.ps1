param([switch]$Rebuild)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$node = Get-Command node.exe -ErrorAction SilentlyContinue
if (!$node -or [version]((& $node.Source --version).TrimStart('v').Split('-')[0]) -lt [version]'24.15.0') {
    throw 'Install Node.js 24.15 or newer for Windows, then run the launcher again.'
}
if (!(Test-Path -LiteralPath (Join-Path $root 'apps/runtime/piik-server.exe'))) {
    throw 'Missing apps/runtime/piik-server.exe. Extract the entire repository before starting.'
}
function Test-BuildFiles($directory, $files) {
    foreach ($file in $files) {
        if (!(Test-Path -LiteralPath (Join-Path $directory $file) -PathType Leaf)) { return $false }
    }
    return $true
}
function Invoke-BuildStep($program, [string[]]$arguments) {
    & $program @arguments
    if ($LASTEXITCODE -ne 0) { throw "Build failed ($LASTEXITCODE): $program $arguments" }
}
$tv = Join-Path $root 'apps/LibreTV'
$dist = if ($env:LUNARIA_TV_DIST) { $env:LUNARIA_TV_DIST } else { '.next-lunaria-site' }
$env:LUNARIA_TV_DIST = $dist
$tvFiles = @('node_modules/next/dist/bin/next', "$dist/BUILD_ID", "$dist/server/app/api/lunaria-health/route.js")
if ($Rebuild -or !(Test-BuildFiles $tv $tvFiles)) {
    Write-Host 'Preparing LibreTV...'
    Push-Location -LiteralPath $tv
    try {
        Invoke-BuildStep 'npm.cmd' @('ci', '--no-audit', '--no-fund')
        Invoke-BuildStep 'npm.cmd' @('run', 'build')
    } finally { Pop-Location }
}
