# NOVA 6.1 Architecture and Delivery Roadmap

## Phase 0 audit result

NOVA remains a layered Windows desktop application. `app/main.py` starts the
application, `app/ui/nova_window.py` owns the floating companion, and
`app/ui/assistant_bridge.py` connects Qt signals to the background assistant
worker. The core path is `AssistantCore` -> local rules/optional
`LLMPlanner` -> `ToolRegistry`/`Executor`; audio, memory, screen awareness,
the bear/portal, and NOVA PLAY remain separate modules.

The original 6.0.4 RC archives are preserved outside this source tree. No
legacy module was replaced to add the 6.1 work.

## Current capability status

| Area | Status | Evidence / boundary |
|---|---|---|
| Local rules assistant | Stable | Existing unit and integration tests |
| SAFE/CONFIRM/BLOCKED execution | Stable | `app/security`, `app/core/executor.py` |
| OpenAI planner | Optional, tested by transport tests | Requires user key and network |
| Ollama planner | Optional, local-only | URL/model validation is enforced; Ollama itself is external |
| Session and persistent memory | Stable with privacy limits | Local JSON storage; no vector database |
| Bear, portal, low-performance mode | Implemented, Windows visual check pending | Qt/UI rendering needs Windows validation |
| Audio/STT/wake word/TTS | Partial, environment dependent | Devices, voices, Vosk models, and Windows APIs are external |
| NOVA PLAY | Non-invasive partial | No autonomous gameplay, memory access, injection, or anti-cheat bypass |
| Persona Manager | Milestone 1 implemented | Validated persistent custom personas; original bear is built-in default |
| Voice Studio profiles | Milestone 1 implemented | Independent profiles and Windows System.Speech selection; cloud voices are not faked |
| NOVA CODE | Planned | No silent file editing or executable AI code path has been added |
| NOVA EDIT | Planned | FFmpeg pipeline is not claimed until implemented and tested |
| NOVA BLENDER | Planned/optional | Blender integration is not claimed until Blender is detected and verified |

## Dependency map

```text
NovaWindow
  -> AssistantBridge -> AssistantCore -> Planner/ToolRegistry/Executor
  -> AudioManager -> microphone/STT/wake/TTS
  -> CharacterWidget/CompanionLifecycle -> bear and portal
  -> PersonaManager + VoiceProfileManager -> persisted user choices

Optional integrations: OpenAI, Ollama, Vosk, Google STT, Windows Speech,
PyAutoGUI, Tesseract, FFmpeg, Blender. Optional integrations must fail closed
or report an explicit unavailable state.
```

## Milestones

1. **Persona and Voice (current):** persistent personas, independent voice
   profiles, safe import/export boundaries, bridge integration, menu selection,
   and regression tests.
2. **NOVA CODE:** read-only repository inspection first, patch previews,
   authorization-gated writes, rollback, dependency/security reports, and
   project-aware tests.
3. **NOVA EDIT:** optional FFmpeg discovery, bounded job queue, progress and
   cancellation, media metadata, subtitles/transcription adapters, and honest
   capability reporting.
4. **NOVA BLENDER:** optional executable discovery, script preview/validation,
   controlled project paths, and verified render/inspection adapters.
5. **Unified workspace and cloud release:** preserve the floating assistant,
   add modular panels, and use GitHub Actions Windows runners for reproducible
   test/package artifacts.

Each milestone must ship with tests, documentation, a changed-file review,
and a complete source archive. A feature remains Planned or Experimental until
the required external software and a real integration test are available.

