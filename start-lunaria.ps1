param([switch]$Rebuild)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$runtime = Join-Path $root 'apps/runtime'
$python = (Get-Command python.exe -ErrorAction Stop).Source
$node = (Get-Command node.exe -ErrorAction Stop).Source
$data = Join-Path $runtime 'private'
$bootstrap = Join-Path $root 'tools/site_launch.py'
& $python -I $bootstrap
if ($LASTEXITCODE -ne 0) { throw 'Site preparation failed. See the message above.' }
& (Join-Path $root 'tools/prepare-preview.ps1') -Rebuild:$Rebuild
function Start-ServiceIfFree($port, $program, $arguments, $directory, $name) {
    $listener = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue
    if ($listener) {
        if ($name -in @('portal', 'libretv')) {
            $probe = if ($name -eq 'portal') { '/api/site/health' } else { '/tv/api/lunaria-health' }
            $kind = if ($name -eq 'portal') { 'lunaria-unified' } else { 'lunaria-tv-unified' }
            try { $health = Invoke-RestMethod -Uri "http://127.0.0.1:${port}${probe}" -TimeoutSec 2 } catch { $health = $null }
            if ($health.kind -ne $kind) { throw "Port $port is running a different version. Stop that local instance before switching." }
            return
        }
        $existing = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener[0].OwningProcess)"
        $entry = if ($arguments.Count) { $arguments | Where-Object { -not $_.StartsWith('-') } | Select-Object -First 1 }
        if ($existing.ExecutablePath -ne $program -or ($entry -and $existing.CommandLine.IndexOf($entry, [StringComparison]::OrdinalIgnoreCase) -lt 0)) {
            throw "Port $port is already in use. Close the other local preview before starting this copy."
        }
        return
    }
    $params = @{ FilePath=$program; WorkingDirectory=$directory; WindowStyle='Hidden'; RedirectStandardOutput=(Join-Path $data "$name.log"); RedirectStandardError=(Join-Path $data "$name.err.log") }
    if ($arguments.Count) { $params.ArgumentList = ($arguments | ForEach-Object { '"' + $_ + '"' }) -join ' ' }
    Start-Process @params
}
Start-ServiceIfFree 8080 $node @((Join-Path $root 'tools\tv-local.cjs')) $root 'libretv'
Start-ServiceIfFree 4173 $python @('-I', (Join-Path $root 'tools\portal.py')) $root 'portal'
$env:PORT='8787'
$env:LISTEN_HOST='127.0.0.1'
if (!$env:PUBLIC_BASE_URL) { $env:PUBLIC_BASE_URL='http://127.0.0.1:8787' }
if (!$env:PIIK_FRAME_PARENT_ORIGIN -and $env:PUBLIC_BASE_URL -eq 'http://127.0.0.1:8787') { $env:PIIK_FRAME_PARENT_ORIGIN='http://127.0.0.1:4173' }
$env:ROOM_DATABASE_PATH=Join-Path $data 'rooms.sqlite'
Start-ServiceIfFree 8787 (Join-Path $runtime 'piik-server.exe') @() $data 'piik'
Write-Output 'Lunaria: http://127.0.0.1:4173/' 
Write-Output 'TV uses your Lunaria account. The old shared password is not used by this launcher.'
