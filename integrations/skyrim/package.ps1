param(
    [string]$OutputDir = "dist\narrAItor",
    [switch]$BuildNative
)

$ErrorActionPreference = "Stop"

$root = $PSScriptRoot
$output = if ([System.IO.Path]::IsPathRooted($OutputDir)) {
    $OutputDir
} else {
    Join-Path $root $OutputDir
}

if ($BuildNative) {
    & (Join-Path $root "skse\build.ps1")
}

$dll = Join-Path $root "skse\build\NarraitorSkyrim.dll"
if (-not (Test-Path -LiteralPath $dll)) {
    throw "Native DLL not found at $dll. Run integrations\skyrim\skse\build.ps1 first."
}

$pluginDir = Join-Path $output "SKSE\Plugins"
$sourceDir = Join-Path $output "Scripts\Source"
$scriptDir = Join-Path $output "Scripts"
New-Item -ItemType Directory -Force -Path $pluginDir, $sourceDir, $scriptDir | Out-Null

Copy-Item -LiteralPath $dll -Destination (Join-Path $pluginDir "NarraitorSkyrim.dll") -Force
Get-ChildItem -LiteralPath (Join-Path $root "papyrus\Source") -Filter "*.psc" |
    Copy-Item -Destination $sourceDir -Force

$compiled = Join-Path $root "papyrus\Compiled"
if (Test-Path -LiteralPath $compiled) {
    Get-ChildItem -LiteralPath $compiled -Filter "*.pex" -ErrorAction SilentlyContinue |
        Copy-Item -Destination $scriptDir -Force
}

Write-Host "Packaged narrAItor Skyrim integration to $output"
