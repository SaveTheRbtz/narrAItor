param(
    [string]$Configuration = "Release",
    [string]$BuildDir = "build",
    [string]$VcpkgRoot = $env:VCPKG_ROOT
)

$ErrorActionPreference = "Stop"

if (-not $VcpkgRoot) {
    $VcpkgRoot = "C:\vcpkg"
}

$toolchain = Join-Path $VcpkgRoot "scripts\buildsystems\vcpkg.cmake"
if (-not (Test-Path -LiteralPath $toolchain)) {
    throw "vcpkg toolchain not found at $toolchain. Set VCPKG_ROOT or bootstrap vcpkg first."
}

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
if (-not (Test-Path -LiteralPath $vswhere)) {
    throw "vswhere.exe was not found. Install Visual Studio with the C++ toolchain."
}

$vsRoot = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $vsRoot) {
    throw "Visual Studio C++ toolchain was not found."
}

$vsDevCmd = Join-Path $vsRoot "Common7\Tools\VsDevCmd.bat"
$cmake = Join-Path $vsRoot "Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe"
$ninja = Join-Path $vsRoot "Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja\ninja.exe"
$compiler = Get-ChildItem -Path (Join-Path $vsRoot "VC\Tools\MSVC") -Directory |
    Sort-Object Name -Descending |
    Select-Object -First 1 |
    ForEach-Object { Join-Path $_.FullName "bin\Hostx64\x64\cl.exe" }

foreach ($tool in @($vsDevCmd, $cmake, $ninja, $compiler)) {
    if (-not (Test-Path -LiteralPath $tool)) {
        throw "Required build tool not found: $tool"
    }
}

function Format-CmdArg {
    param([string]$Value)

    if ($Value -match '[\s&|<>]') {
        return '"' + $Value + '"'
    }
    return $Value
}

Push-Location $PSScriptRoot
try {
    $configureArgs = @(
        "-S", ".",
        "-B", $BuildDir,
        "-G", "Ninja",
        "-DCMAKE_BUILD_TYPE=$Configuration",
        "-DCMAKE_TOOLCHAIN_FILE=$toolchain",
        "-DVCPKG_TARGET_TRIPLET=x64-windows-static",
        "-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded",
        "-DCMAKE_MAKE_PROGRAM=$ninja",
        "-DCMAKE_CXX_COMPILER=$compiler"
    )
    $buildArgs = @("--build", $BuildDir, "--config", $Configuration)

    $configureCommand = (Format-CmdArg $cmake) + " " + (($configureArgs | ForEach-Object { Format-CmdArg $_ }) -join " ")
    $buildCommand = (Format-CmdArg $cmake) + " " + (($buildArgs | ForEach-Object { Format-CmdArg $_ }) -join " ")
    $command = '"' + $vsDevCmd + '" -arch=x64 -host_arch=x64 >nul && set "VCPKG_ROOT=' + $VcpkgRoot + '" && ' + $configureCommand + " && " + $buildCommand

    & cmd.exe /s /c $command
    if ($LASTEXITCODE -ne 0) {
        throw "SKSE build failed with exit code $LASTEXITCODE."
    }
}
finally {
    Pop-Location
}
