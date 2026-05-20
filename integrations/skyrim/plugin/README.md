# narrAItor Skyrim Plugin

`Spriggit_data` is the source of truth for `narrAItor.esp`.

The plugin is intentionally tiny: it creates one ESL-flagged ESP with a
start-game quest, a forced `PlayerRef` alias, and `NarraitorPlayerAlias`
attached to that alias. It also contains a hidden persistent `Cassian Veyr`
actor reference used as the subtitle speaker so narrator lines do not appear as
player dialogue. The Papyrus script files still live under
`integrations/skyrim/papyrus`.

Build:

```powershell
.\integrations\skyrim\plugin\build.ps1 `
  -DotNetRoot C:\path\to\dotnet9 `
  -SpriggitCliZip C:\Users\savet\Downloads\SpriggitCLI.zip
```

Build and install into the default Mod Organizer profile:

```powershell
.\integrations\skyrim\plugin\build.ps1 `
  -DotNetRoot C:\path\to\dotnet9 `
  -SpriggitCliZip C:\Users\savet\Downloads\SpriggitCLI.zip `
  -Install
```

Spriggit `0.40` requires a .NET 9 SDK visible to `dotnet`. `-DotNetRoot`
prepends an SDK install to `PATH` for this build without changing the system
installation.
