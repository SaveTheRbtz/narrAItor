param(
    [string] $OutputPath,
    [string] $SpriggitCli,
    [string] $SpriggitCliZip,
    [string] $DotNetRoot,
    [string] $ModOrganizerRoot = "C:\Mod.Organizer",
    [switch] $Install
)

$ErrorActionPreference = "Stop"

$pluginRoot = $PSScriptRoot
$spriggitData = Join-Path $pluginRoot "Spriggit_data"
if (-not $OutputPath) {
    $OutputPath = Join-Path (Split-Path $pluginRoot -Parent) "dist\narrAItor.esp"
}

if ($DotNetRoot) {
    $dotnet = Join-Path $DotNetRoot "dotnet.exe"
    if (-not (Test-Path -LiteralPath $dotnet)) {
        throw "DotNetRoot does not contain dotnet.exe: $DotNetRoot"
    }
    $env:DOTNET_ROOT = $DotNetRoot
    $env:PATH = "$DotNetRoot;$env:PATH"
}

$dotnetSdks = & dotnet --list-sdks
if (-not ($dotnetSdks -match "^9\.")) {
    throw "Spriggit.Yaml.Skyrim 0.40 requires a .NET 9 SDK visible to dotnet. Pass -DotNetRoot <path> or install the .NET 9 SDK."
}

if (-not $SpriggitCli) {
    if ($env:SPRIGGIT_CLI) {
        $SpriggitCli = $env:SPRIGGIT_CLI
    } else {
        if (-not $SpriggitCliZip) {
            $downloadZip = Join-Path $env:USERPROFILE "Downloads\SpriggitCLI.zip"
            if (Test-Path -LiteralPath $downloadZip) {
                $SpriggitCliZip = $downloadZip
            }
        }
        if ($SpriggitCliZip) {
            $toolDir = Join-Path $env:TEMP "narraitor-spriggit-cli"
            if (Test-Path -LiteralPath $toolDir) {
                Remove-Item -LiteralPath $toolDir -Recurse -Force
            }
            Expand-Archive -LiteralPath $SpriggitCliZip -DestinationPath $toolDir -Force
            $SpriggitCli = Join-Path $toolDir "Spriggit.CLI.exe"
        }
    }
}

if (-not $SpriggitCli -or -not (Test-Path -LiteralPath $SpriggitCli)) {
    throw "Spriggit.CLI.exe was not found. Pass -SpriggitCli, set SPRIGGIT_CLI, or pass -SpriggitCliZip."
}

New-Item -ItemType Directory -Path (Split-Path $OutputPath -Parent) -Force | Out-Null
& $SpriggitCli create-plugin -i $spriggitData -o $OutputPath

if ($Install) {
    $running = Get-Process ModOrganizer,ModOrganizer64,SkyrimSE -ErrorAction SilentlyContinue
    if ($running) {
        $names = ($running | ForEach-Object { "$($_.ProcessName)($($_.Id))" }) -join ", "
        throw "Refusing to install while Mod Organizer or Skyrim is running: $names"
    }

    $modDir = Join-Path $ModOrganizerRoot "mods\narrAItor"
    New-Item -ItemType Directory -Path $modDir -Force | Out-Null
    Copy-Item -LiteralPath $OutputPath -Destination (Join-Path $modDir "narrAItor.esp") -Force

    $profile = Join-Path $ModOrganizerRoot "profiles\Default"
    $modlistPath = Join-Path $profile "modlist.txt"
    $pluginsPath = Join-Path $profile "plugins.txt"
    $loadorderPath = Join-Path $profile "loadorder.txt"

    function Set-UniqueLine($Path, $Line, $Pattern) {
        if (-not (Test-Path -LiteralPath $Path)) {
            New-Item -ItemType File -Path $Path -Force | Out-Null
        }
        $lines = [System.Collections.Generic.List[string]]::new()
        foreach ($existing in (Get-Content -LiteralPath $Path -ErrorAction SilentlyContinue)) {
            if ($existing -notmatch $Pattern) {
                $lines.Add($existing)
            }
        }
        $lines.Add($Line)
        Set-Content -LiteralPath $Path -Value $lines -Encoding UTF8
    }

    Set-UniqueLine $modlistPath "+narrAItor" "^[+-]narrAItor$"
    Set-UniqueLine $modlistPath "-Mantella" "^[+-]Mantella$"
    Set-UniqueLine $pluginsPath "*narrAItor.esp" "^[*]?narrAItor\.esp$"
    Set-UniqueLine $loadorderPath "narrAItor.esp" "^[*]?narrAItor\.esp$"
}

Get-Item -LiteralPath $OutputPath
