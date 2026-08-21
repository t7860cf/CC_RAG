$ErrorActionPreference = "Stop"

$ProductRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location (Join-Path $ProductRoot "apps\web")

npm run dev
