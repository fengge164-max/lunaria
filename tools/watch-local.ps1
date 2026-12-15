$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$private = (New-Item -ItemType Directory -Force (Join-Path $root 'apps/runtime/private')).FullName
$env:PORT = '8787'
$env:LISTEN_HOST = '127.0.0.1'
$env:PUBLIC_BASE_URL = 'http://127.0.0.1:8787'
$env:PIIK_FRAME_PARENT_ORIGIN = 'http://127.0.0.1:4173'
$env:ROOM_DATABASE_PATH = Join-Path $private 'rooms.sqlite'
Push-Location -LiteralPath $private
try { & (Join-Path $root 'apps/runtime/piik-server.exe'); exit $LASTEXITCODE } finally { Pop-Location }
