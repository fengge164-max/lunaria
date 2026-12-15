$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../apps/LibreTV')).Path
$paths = @(git -C $repo ls-files) + @('public/lunaria-return.html','public/lunaria-tv.webp','public/lunaria-horizon.webp') | Where-Object { $_ -ne 'public/lunaria-source.zip' } | Sort-Object -Unique
$dest = Join-Path $repo 'public/lunaria-source.zip'
$tmp = Join-Path ([IO.Path]::GetTempPath()) (New-Guid).Guid
try {
    $zip = [IO.Compression.ZipFile]::Open($tmp, 'Create')
    try {
        foreach ($path in $paths) {
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, (Join-Path $repo $path), "LibreTV/$path")
        }
    } finally { $zip.Dispose() }
    Copy-Item -LiteralPath $tmp -Destination $dest -Force
} finally { if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp } }
