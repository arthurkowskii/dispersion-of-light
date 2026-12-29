# Development helper: download the FFmpeg "essentials" build into tools/ffmpeg.
# This build is GPLv3 and intended for local development only; see third_party/stem-fission/NOTICE.md
# before distributing the application.
param(
    [string]$InstallDir = (Join-Path $PSScriptRoot "..\tools\ffmpeg"),
    [string]$Url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
)

$ErrorActionPreference = "Stop"
$tmp = Join-Path $env:TEMP ("dispersion-ffmpeg-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tmp | Out-Null
try {
    $zip = Join-Path $tmp "ffmpeg.zip"
    Write-Host "Téléchargement de FFmpeg..."
    Invoke-WebRequest -Uri $Url -OutFile $zip
    Expand-Archive -Path $zip -DestinationPath $tmp
    $root = Get-ChildItem -Path $tmp -Directory | Where-Object { Test-Path (Join-Path $_.FullName "bin\ffmpeg.exe") } | Select-Object -First 1
    if (-not $root) { throw "Archive FFmpeg inattendue (bin/ffmpeg.exe introuvable)." }
    New-Item -ItemType Directory -Path (Join-Path $InstallDir "bin") -Force | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $InstallDir "licenses") -Force | Out-Null
    Copy-Item (Join-Path $root.FullName "bin\ffmpeg.exe") (Join-Path $InstallDir "bin\ffmpeg.exe") -Force
    Copy-Item (Join-Path $root.FullName "bin\ffprobe.exe") (Join-Path $InstallDir "bin\ffprobe.exe") -Force
    if (Test-Path (Join-Path $root.FullName "LICENSE")) {
        Copy-Item (Join-Path $root.FullName "LICENSE") (Join-Path $InstallDir "licenses\LICENSE") -Force
    }
    if (Test-Path (Join-Path $root.FullName "README.txt")) {
        Copy-Item (Join-Path $root.FullName "README.txt") (Join-Path $InstallDir "licenses\README.txt") -Force
    }
    Write-Host "FFmpeg installé dans $InstallDir"
} finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
