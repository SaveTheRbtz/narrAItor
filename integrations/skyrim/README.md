# narrAItor Skyrim Integration

This integration is intentionally split into two layers:

- `skse/`: a CommonLibSSE NG plugin skeleton for native event capture, HTTP transport,
  and narrator subtitle/audio handoff.
- `papyrus/`: a thin quest script for Papyrus-friendly events and completed dialogue
  transcript submission.

The Skyrim backend contract is:

- `POST /v1/skyrim/events` to append one event to the backend tail.
- `POST /v1/skyrim/narration/poll` to ask whether a narration response is ready.

## Runtime Flow

1. SKSE and Papyrus submit useful gameplay events to `POST /v1/skyrim/events`.
2. Each event carries `search_text` for automatic RAG prefetch and a separate structured `payload`
   for the narrator prompt.
3. The backend keeps a recent event tail per session and event submission always returns
   `204 No Content` after accepting the event.
4. The SKSE plugin polls `POST /v1/skyrim/narration/poll` every 30 seconds.
5. The backend returns `204 No Content` until there are new events, no active narration, and at
   least 15 seconds have passed without a new event.
6. When ready, the backend selects the main new event for RAG prefetch, narrates from the full
   retained tail, and returns `text`, `subtitle_text`, and voiceover WAV metadata.
7. Skyrim downloads the returned voiceover WAV, plays it from the SKSE plugin, and displays
   `subtitle_text` for the audio duration.

## Event Priority

High-value events:

- combat: combat state, death, bleedout
- focus and interaction: activate, dialogue, nearby/radiant dialogue lines
- world progress: location changes and fast travel
- quest progress: quest stages and objectives
- reading and time: book/note/scroll read, sleep, wait

Medium-value events:

- scene and radiant activity inferred from dialogue/topic lines
- selected activations near the player

Low/niche events:

- equipment changes, inventory transfers, individual hits, spell casts/effects
- NiNode update, object lifecycle plumbing, form delete, translation events

The bridge should filter aggressively to the player, current conversation actors, followers,
hostile actors, the crosshair target, and nearby named actors.

## Current Status

This is a greenfield scaffold. The backend API and typed Python adapter are implemented. The
SKSE/Papyrus files define the intended build and protocol shape, native sinks cover the first
high-signal event set, completed dialogue is emitted as a transcript event, and subtitles are
inserted through `RE::SubtitleManager`. The native plugin submits events directly and leaves
narration policy to the backend. A local CommonLibSSE NG build has been validated with
`skse/build.ps1`.

## Native Build

Prerequisites:

- Visual Studio with the C++ toolchain.
- vcpkg at `VCPKG_ROOT`, or `C:\vcpkg` by default.

Build:

```powershell
.\integrations\skyrim\skse\build.ps1
```

The output DLL is written to `integrations/skyrim/skse/build/NarraitorSkyrim.dll`.

## Package

```powershell
.\integrations\skyrim\package.ps1 -BuildNative
```

The package is written to `integrations/skyrim/dist/narrAItor`. It includes the SKSE plugin DLL and
Papyrus source files. If compiled Papyrus `.pex` files are present under
`integrations/skyrim/papyrus/Compiled`, they are copied into `Scripts/` as well.
