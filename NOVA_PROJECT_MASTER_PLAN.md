# NOVA — Master Project Record, Audit & Roadmap

> **Document purpose:** the single working reference for what NOVA already contains, what is only partially implemented, what is broken or unverified, what the project is intended to become, and the order in which work should proceed.
>
> **Prepared:** 17 December 2026  
> **Audited source archive:** `NOVA-6.1.2-wip.zip` (uploaded 11 December 2026)  
> **Archive layout:** top-level `NOVA/` directory; 211 ZIP entries including directories; source, assets, tests, packaging files and documentation are present.  
> **Repository:** `momoh-lang/Nova-windows` (private; default branch `main`).

## 1. How to read this document

Status labels are deliberately strict:

- **Implemented in source** — code or assets are present in the audited ZIP. This does not automatically mean the feature has been tested on a real Windows PC.
- **Partially implemented** — some architecture or controls exist, but the user-facing feature or end-to-end behavior is incomplete.
- **Planned** — a design or roadmap item only; do not describe it as available.
- **Needs repair** — source inspection found a concrete defect, mismatch, or incomplete connection.
- **Needs Windows verification** — code exists, but the required Windows device, UI, installer, driver, voice, or real application was not available for validation.
- **Not verified in this audit** — no claim is made either way until the relevant files or behavior are checked.

This document separates evidence from plans. A name in a menu, profile, test, README, or roadmap is not proof that the full feature works.

## 2. Project identity and product direction

NOVA is a **Windows desktop AI companion and computer assistant**, built in Python with a PySide6 interface. The existing project must be extended, not discarded and rebuilt as an unrelated application or web app.

### Visual identity to preserve

- The original NOVA companion is a soft, white teddy-bear character.
- The signature environment is a violet/purple portal with restrained blue/purple glow.
- The character should remain recognizable across future visual upgrades.
- Existing idle, listening, thinking, executing, speaking, error, sleeping, completion and portal states should not be removed during feature work.
- Keep the floating companion concept and the existing desktop workflow. New tools can open dedicated panels while the companion remains available.

### Product ambition

NOVA is intended to grow into one desktop workspace with these major capabilities:

1. **NOVA Assistant** — voice/text conversation and controlled computer assistance.
2. **NOVA PLAY** — non-invasive game co-pilot assistance.
3. **NOVA CODE** — professional coding help and project-level software engineering.
4. **NOVA EDIT** — guided video and image editing workflows.
5. **NOVA BLENDER** — Blender project and scene assistance.
6. **Persona Studio** — multiple selectable and custom assistant personalities/characters.
7. **Voice Studio** — independent voice profiles, language selection, tuning and genuine voice previews.
8. **Unified workspace** — one coherent interface, settings system, permissions model and release process.

The above is the intended destination, not a statement that all modules are already complete.

## 3. Current source baseline: NOVA 6.1.2 WIP

The latest source archive located for this audit is `NOVA-6.1.2-wip.zip`. The ZIP contains the following important areas:

- `app/main.py` — application startup.
- `app/ui/nova_window.py` — main floating window, companion integration and context menus.
- `app/ui/assistant_bridge.py` — Qt-to-assistant worker bridge and response/audio routing.
- `app/ui/settings_dialog.py` — settings interface.
- `app/core/` — assistant orchestration, execution and activity logging.
- `app/ai/` — provider selection, command planning and plan representation.
- `app/tools/` — tool registry and built-in/extra tools.
- `app/computer/` — computer backend, installed-app catalog and discovery.
- `app/audio/` — microphone, speech recognition, wake word, language detection and interruption.
- `app/voice/` — text-to-speech, voice profiles and audio signal-processing functions.
- `app/persona/` — persistent persona data model and manager.
- `app/character/` — character state, companion lifecycle, widget, motion, sprites and 3D bear rendering.
- `app/memory/` — session and persistent local memory.
- `app/screen/` — screen awareness/perception.
- `app/game/` — game assistant logic.
- `app/security/` — safety checks, STOP handling and escape watcher.
- `app/config/` — settings, language and secret handling.
- `app/utils/` — paths, startup, logging, geometry, text normalization and single-instance logic.
- `assets/` — icon, bear reference and state sprites.
- `tests/unit/` — unit tests.
- `tests/windows_integration/` — tests intended for real Windows integration.
- `tests/helpers/` — fakes and Qt test stubs.
- `.github/workflows/windows-build.yml` — Windows build workflow.
- `packaging/` — PyInstaller and Inno Setup configuration.
- `tools/` — build, sprite, checksum and release verification utilities.
- Root documentation includes `README.md`, `CHANGELOG.md`, `TEST_REPORT.md`, `KNOWN_ISSUES.md`, `SECURITY_AUDIT.md`, and `WINDOWS_RELEASE_GUIDE.md`.

### 3.1 What the existing architecture does

The documented and source-visible main flow is:

```text
app/main.py
  -> NovaWindow
      -> AssistantBridge
          -> AssistantCore
              -> local command/rule handling
              -> optional LLMPlanner
              -> ToolRegistry
              -> Executor + safety/permission/confirmation checks
      -> AudioManager
          -> microphone / STT / wake word / interruption
          -> SpeechOutput (Windows TTS)
      -> Companion / character widget / bear / portal
      -> PersonaManager + VoiceProfileManager
      -> optional screen awareness and NOVA PLAY
```

Optional providers and integrations must fail clearly when missing. A feature must not silently claim success if an external application, model, voice, or device is unavailable.

## 4. Implemented capabilities in the source

The following are present in the audited source. Their real-world Windows behavior remains subject to the verification notes later in this document.

### 4.1 Assistant and command handling

- Local rule-based command handling is the default path.
- The assistant supports text input and a voice/audio workflow.
- The command planner can represent multi-step plans.
- Multi-command requests are supported by the documented command path.
- The tool registry describes available tools and validates tool calls.
- The executor runs approved actions and returns structured outcomes.
- The architecture distinguishes successful execution, failure, cancellation and blocked actions.
- Clarifying questions are supported for some ambiguous or incomplete commands.
- The assistant worker has recovery logic intended to restart after an unexpected worker failure.
- The activity log exists and has controls intended to reduce sensitive command detail in logs.

### 4.2 Computer interaction and application discovery

Source modules exist for:

- Discovering installed applications.
- Cataloging applications and shortcuts.
- Opening programs and supported game launchers.
- Computer backend operations.
- Window/process-related operations.
- Keyboard and mouse automation through optional dependencies.
- Clipboard support and related Windows helpers.
- File operations with safety checks and protected-path handling.

**Important boundary:** the presence of a backend or automation library does not mean every Windows application or game is supported. Real paths, permissions, launchers and device behavior need Windows testing.

### 4.3 Safety, permissions and interruption

The source contains:

- SAFE / CONFIRM / BLOCKED-style action handling.
- Permission checks for sensitive computer operations.
- Action-specific confirmation flows.
- Protected-path checks and a trash-oriented deletion flow.
- STOP handling propagated through assistant/executor/worker paths.
- An Escape watcher intended to stop execution while active.
- Interruption support for speech output and audio work.
- A test-mode guard intended to prevent unit tests from controlling the real computer.
- Restrictions on exposing powerful command execution through ordinary AI-generated natural-language plans.

These controls must be preserved. New modules must use the same permission and confirmation architecture rather than adding a separate unrestricted execution route.

### 4.4 AI providers

- Local rules remain available without an external AI provider.
- Optional OpenAI planner/provider support exists and requires the user's own key and network access.
- Optional Ollama provider support exists for local model use.
- Ollama model configuration is separate from OpenAI model configuration.
- The documented default Ollama model is `llama3`.
- Ollama endpoint validation is intended to restrict connections to localhost/127.0.0.1 and reject unsafe URL forms and redirects.
- Provider failures are expected to return controlled errors rather than crash the whole assistant.

**Not guaranteed:** an API key, internet access, an installed Ollama model, or good model output is not bundled with NOVA.

### 4.5 Memory and privacy

- Session memory exists.
- Persistent local memory exists as an optional feature and is documented as disabled by default.
- Memory storage has corruption/failure handling and backward-compatibility logic.
- The source includes Windows DPAPI-related protection paths when available, with compatibility considerations for older files.
- Secrets are handled separately from ordinary settings and are intended to be redacted from logs.
- Screen awareness and OCR are opt-in/on-demand according to the project documentation, not silently always-on.
- Screen capture and microphone access require explicit attention to privacy indicators and settings.

**Privacy rule for future work:** do not send local memory, screenshots, source code, media, API keys or other private data to a cloud service without clear user action, a visible explanation and appropriate settings.

### 4.6 Audio, speech recognition and wake word

The source contains modules for:

- Microphone management and microphone testing.
- Speech-to-text workflow.
- Language detection.
- Wake-word detection and wake controller.
- Audio manager and listening worker.
- Interruption handling.
- Text-to-speech output.

Known dependencies and external requirements include microphone hardware/permissions, optional Vosk models, speech recognition services or local engines, and Windows speech voices. Wake-word model files are not bundled in the source archive.

### 4.7 Character, animation and portal

Source and assets exist for:

- White teddy-bear identity and reference image.
- Sprite states including idle, listening, thinking, executing, speaking, error, sleeping, walking and done.
- Character widget and companion lifecycle.
- A code-rendered 3D-style bear implementation.
- Motion and sprite handling.
- Violet portal/companion completion lifecycle.
- Low-performance mode documented to reduce animation/update cadence.
- Icon generation and character preview tools.

**Needs Windows visual verification:** transparency, drag behavior, animation smoothness, actual frame rate, display scaling, multi-monitor placement, tray behavior and visual quality on real hardware.

### 4.8 NOVA PLAY

- A game-assistant module and example game-profile data exist.
- The intended current direction is a non-invasive co-player, not an autonomous player.
- It must not read or alter protected game memory, inject code, bypass anti-cheat, or interfere with game protections.
- The source documentation explicitly says autonomous gameplay is not implemented.

### 4.9 Packaging and developer tooling

The archive includes:

- Python dependency lists.
- Windows setup/check scripts.
- Windows build batch script.
- PyInstaller spec.
- Inno Setup script.
- Version metadata.
- Portable package and checksum utilities.
- Release verification tools.
- GitHub Actions workflow using a Windows runner.
- Windows release guide.

These are build tools and configuration, not proof that a finished EXE or installer was produced. The audited ZIP does not contain a verified final `NOVA.exe` or `NOVA-Setup.exe`.

## 5. Persona and Voice audit — highest-priority repair area

The 6.1 work adds real foundations, but the 6.1.2 WIP source does **not** yet deliver the full multi-character and voice-studio experience described in the product vision.

### 5.1 Persona Manager: what exists

File: `app/persona/manager.py`

Implemented in source:

- A `Persona` data model.
- A built-in `NOVA Original` persona.
- Local persistence in a personas JSON file.
- Validated identifiers and bounded text fields.
- Custom persona add/remove operations.
- Import/export support.
- Active persona selection.
- Persona fields for description, system prompt, linked voice profile, character style, visual theme and animation names.
- The persona system prompt is intended to influence assistant style, not grant permissions or change the executor's safety rules.

### 5.2 Persona Manager: what is missing

- Only **one built-in persona object** is seeded: NOVA Original.
- The ten named concepts (Spider-Man, Batman, Genius, Robot, Shadow, Hero, Assistant, Funny and Professor, alongside NOVA Original) are **not ten fully seeded, selectable persona objects** in the audited manager.
- A complete Persona Studio graphical editor is not present as a dedicated studio.
- There is no verified end-to-end workflow for creating a persona, assigning a visual character, assigning a voice, previewing it, saving it and switching it live.
- The `character_style`, `visual_theme` and `animations` fields are metadata; the presence of those fields alone does not prove that the character renderer changes to a distinct character for every persona.
- There is no verified unlimited character asset library or character pack manager.

### 5.3 Voice profiles: what exists

File: `app/voice/studio.py`

The source defines ten themed built-in voice profiles:

1. NOVA Original
2. Spider-Man (original voice profile concept)
3. Batman (original deep voice profile concept)
4. Genius
5. Robot
6. Shadow
7. Hero
8. Assistant
9. Funny
10. Professor

It also includes two legacy Windows profiles: Windows Arabic and Windows English.

The profile model stores fields such as:

- Language and provider.
- Windows voice name and language-specific voice-name mapping.
- Rate and volume.
- Register and pitch.
- Timbre.
- Expressiveness and stability.
- Effect labels.
- Preferred gender/age metadata.
- Description.
- Built-in/custom status.

The manager supports listing, selecting, adding, updating, duplicating, removing custom profiles, exporting/importing profiles, resetting built-ins and migrating stored profile data.

### 5.4 Voice pipeline: confirmed incomplete connection

Files: `app/voice/tts.py`, `app/voice/dsp.py`, `app/voice/studio.py`

The current TTS implementation uses Windows `System.Speech` through a PowerShell process. In the inspected `SpeechOutput.speak()` path, the profile values actually passed into the speech script are:

- `rate`
- `volume`
- `voice_name`

The TTS path does **not** currently call the DSP processing pipeline for pitch/timbre/effects. The DSP module contains functions for pitch shifting and audio effects, but their presence does not mean they are connected to generated speech.

Consequences:

- A Batman profile can store a very-low register, -5 semitone pitch target, rough timbre and deep/rough/cinematic effect labels, but the current TTS path does not apply those values to the spoken audio.
- A Spider-Man profile can store a higher, brighter, faster, more expressive target, but the current TTS path does not apply the complete profile behavior.
- The actual voice still depends on installed Windows voices and their language support.
- A profile is not a new neural voice by itself. It cannot guarantee a natural, distinct, cinematic voice simply because its metadata says so.
- A missing Arabic or English Windows voice may lead to fallback behavior or poor pronunciation.

### 5.5 Voice selection routing: confirmed mismatch to fix

In `app/ui/assistant_bridge.py`, `set_voice_profile()` stores the selected profile in settings. However, the response speech path currently derives the profile ID from the active persona's `voice_profile_id` first, falling back to the setting only if the persona does not have that field.

This can cause the separately selected voice-menu choice to be ignored while a persona has its own linked voice profile.

**Required repair:** define one explicit precedence policy and implement it consistently. Recommended behavior:

1. If the user explicitly selected an independent active voice profile, use it.
2. If the user chose “follow persona voice”, use the persona-linked profile.
3. Show the effective voice in the UI.
4. Persist both choices without silently overwriting one with the other.
5. Add tests proving that changing persona and changing voice behave predictably.

### 5.6 Voice Studio user interface still needed

The current UI exposes context-menu selection of personas and voice profiles. That is not yet a full Voice Studio.

Required user-facing features:

- Dedicated Voice Studio panel.
- List of available profiles and the currently effective profile.
- Arabic/English voice assignment with clear language indicators.
- Installed Windows voice discovery and availability status.
- Preview/test phrase button for each language.
- Rate and volume controls.
- Pitch/register/timbre/effects controls only when the selected engine can truly apply them.
- Clear labels for unsupported settings rather than fake controls.
- Save, duplicate, reset and delete-custom-profile actions.
- Import/export with validation and safe file handling.
- Preview cancellation/STOP support.
- Error messages when a voice is missing or the current provider cannot support a requested effect.

### 5.7 Persona Studio user interface still needed

Required features:

- Create, edit, duplicate and delete custom personas.
- Name, description, behavior/personality instructions and language preferences.
- Assign an existing voice profile or choose “follow active voice”.
- Choose a visual identity from original/licensed/user-owned assets.
- Configure allowed animation states.
- Preview persona before saving.
- Show which settings are metadata-only and which are connected to working render/audio behavior.
- Keep persona instructions unable to grant themselves new computer permissions.
- Provide safe import/export and migration.
- Seed the planned starter personas only after each has a verified identity, behavior and voice mapping.

### 5.8 Character and voice licensing

The names Spider-Man and Batman were requested as character ideas. Do not bundle copyrighted logos, official character art, movie/game footage, actor voice recordings, or copied performances without the necessary rights.

The safe implementation target is:

- Original superhero personas inspired only by broad, non-proprietary traits.
- An original youthful, quick, expressive voice style for the web-themed hero.
- An original low-register, calm, rough, cinematic voice style for the dark detective hero.
- User-owned or properly licensed character images and voice assets.
- No claim that an original synthetic voice is the official voice or an exact copy of an actor.

## 6. Known issues and repair backlog

This section is a working backlog. Items marked confirmed were directly supported by source inspection in the 6.1.2 WIP archive. Items marked verification are checks that still need a real environment or a more focused test.

### P0 — Fix before claiming Persona/Voice milestone complete

1. **[CONFIRMED] Voice menu selection can be overridden by persona mapping.** Fix active voice selection precedence in `assistant_bridge.py`; add regression tests.
2. **[CONFIRMED] Pitch/timbre/effect fields are not applied by the current TTS output path.** Either connect a real supported audio-processing pipeline or clearly mark unsupported fields; never pretend the settings change the sound.
3. **[CONFIRMED] Ten themed voice profiles exist, but only NOVA Original is a built-in persona.** Add real persona objects or change the UI/docs so they do not imply ten selectable characters already exist.
4. **[CONFIRMED] Full Persona Studio and Voice Studio interfaces are not present.** Build dedicated panels and wire them to the managers.
5. **[CONFIRMED] No proof of distinct per-persona character rendering.** Connect persona visual metadata to actual character rendering or mark it as future work.
6. **[CONFIRMED] Voice preview is not established as a complete feature.** Add real preview using the selected provider and voice, with STOP.
7. **[CONFIRMED] Voice profile language-specific mapping is stored, but TTS currently reads the single `voice_name` field.** Wire language-specific `voice_for(language)` selection into the speech path and test Arabic/English switching.
8. **[CONFIRMED] Current voice engine is Windows System.Speech only.** Keep provider availability explicit; do not show cloud/local providers as usable until adapters exist.

### P1 — Reliability, safety and usability

9. **[VERIFY] Review settings persistence and migration** for persona IDs, voice IDs and active profile precedence. Test missing, deleted, malformed and legacy values.
10. **[VERIFY] Review PersonaManager import collisions.** Imported custom personas can use an existing custom ID; define whether import should reject, replace, or generate a new ID, and test it.
11. **[VERIFY] Review voice-profile import collision handling** and ensure imports cannot silently overwrite built-in profiles or unrelated custom profiles.
12. **[VERIFY] Ensure profile deletion does not leave dangling persona voice references.** Define fallback and show it to the user.
13. **[VERIFY] Add UI status for unavailable Windows voices** and unsupported language combinations.
14. **[VERIFY] Ensure all audio/preview jobs are cancellable** and do not leave PowerShell processes running after STOP or application shutdown.
15. **[VERIFY] Test microphone open/close races and device switching** on actual Windows devices.
16. **[VERIFY] Test wake-word false positives and false negatives** using real Arabic and English recordings. The existing test report documents some text-matching false-positive cases; do not change thresholds without real samples.
17. **[VERIFY] Test character window transparency and portal timing** on Windows, including high-DPI and multiple monitors.
18. **[VERIFY] Test application startup, tray behavior, single-instance lock and shutdown** on Windows.
19. **[VERIFY] Check log redaction** with actual error tracebacks and fake secrets; no tokens, passwords, full private prompts or private media paths should leak.
20. **[VERIFY] Test memory corruption/recovery and DPAPI migration** on Windows.
21. **[VERIFY] Re-check screen capture privacy indicators** and make sure capture occurs only after explicit activation/request.
22. **[VERIFY] Re-check terminal/window detection limitations** when optional `pygetwindow` or UI Automation dependencies are absent.
23. **[VERIFY] Test STOP behavior for every long-running operation** and make status messages distinguish “stop requested” from “operation has fully stopped”.

### P2 — Release and repository engineering

24. **[CONFIRMED] The repository was empty when inspected.** This master document is the first planned repository artifact; the full source archive still needs to be added.
25. **[VERIFY] Add the audited source tree** to the repository without committing personal `.env`, API keys, logs, local memory, caches, build output or private user data.
26. **[VERIFY] Add a clean README** that clearly identifies current release, install/build steps, feature status and limitations.
27. **[VERIFY] Make GitHub Actions produce a complete release set.** Current workflow installs build dependencies, runs tests, builds with PyInstaller and runs the packaged self-test; it does not explicitly install Inno Setup or clearly run the full Windows integration suite.
28. **[VERIFY] Confirm artifact paths exist** before upload; include portable ZIP and SHA-256 outputs if those are part of the intended release.
29. **[VERIFY] Add a release manifest** containing version, commit SHA, Python version, test summary, build artifact names and known limitations.
30. **[VERIFY] Test installer install/upgrade/uninstall** on clean Windows 10 and Windows 11.
31. **[VERIFY] Test installed and portable modes** including Arabic paths, spaces, non-admin account, writable/unwritable directories and retained user data.
32. **[VERIFY] Verify code signing and SmartScreen expectations.** Do not claim the app is signed if it is not.
33. **[VERIFY] Add repository collaboration rules:** feature branches, small commits, pull requests, review before merging, and no shared personal tokens/passwords.

## 7. Existing test evidence and what it does not prove

The ZIP's `TEST_REPORT.md` is dated **30 November 2026** and reports:

- 366 unit tests.
- 0 failures and 0 errors in that recorded run.
- 8 skipped tests due to optional image/sprite dependencies not being installed.
- 3 documented expected failures related to wake-word text matching.
- Legacy script checks: audio flow 26/26, assistant core 52/52, modules 32/32.
- Qt logic was tested using a Qt stub, not a real Windows GUI.

The report explicitly lists real Windows areas not verified, including:

- PySide6 UI rendering and transparency.
- Real microphone and audio hardware.
- Windows System.Speech voice behavior.
- Mouse/keyboard automation and actual process operations.
- Windows Escape key watcher.
- Windows locking and registry startup.
- OCR/UI Automation.
- Actual batch script execution in cmd.exe.
- PyInstaller EXE, self-test, portable ZIP and installer.
- Inno Setup installation/uninstallation.
- Actual Vosk model accuracy and wake-word performance.

**Audit execution note:** a fresh `python run_tests.py --report` attempt was started against the extracted 6.1.2 WIP source during this audit, but the command exceeded the available execution window before a final summary was produced. Therefore this document does not claim a fresh passing test run. Re-run the suite in GitHub Actions and retain the resulting report.

## 8. Windows build and release workflow

The archive contains `.github/workflows/windows-build.yml`, configured for manual dispatch and tags matching `v6.*`. It uses a `windows-latest` runner and Python 3.12. Its current steps include:

1. Checkout.
2. Set up Python.
3. Install `requirements-build.txt`.
4. Run `python run_tests.py --report`.
5. Build with PyInstaller using `packaging/nova.spec`.
6. Run `dist/NOVA/NOVA.exe --selftest`.
7. Attempt to run Inno Setup only if its compiler is already available.
8. Upload build folders and `TEST_REPORT.md`.

Important limitations:

- A successful cloud build is not the same as testing the app on a user's actual Windows PC.
- The workflow does not explicitly install Inno Setup in the current YAML.
- The current YAML does not explicitly run the opt-in `tests/windows_integration` suite.
- The current workflow should be reviewed for portable ZIP and checksum generation before being treated as a complete release pipeline.
- GitHub Actions minutes, artifact retention and service limits may apply.
- No API keys or private user data belong in the repository.

## 9. Planned modules — detailed requirements

### 9.1 NOVA CODE

**Goal:** turn NOVA into a project-aware coding assistant, not merely a chat box that emits code snippets.

Required capabilities:

- Open a local project folder or a user-selected ZIP.
- Build a safe file tree and project summary.
- Detect languages, frameworks, package managers and entry points.
- Read multiple related files and explain how they connect.
- Search for functions, classes, imports, configuration and dependencies.
- Generate complete multi-file changes.
- Show a patch/diff preview before changing files.
- Require explicit approval before writing, deleting, moving or executing project files.
- Create backups or restore points before applying changes.
- Support rollback of a change set.
- Run approved tests and capture their output.
- Explain failures and propose narrow fixes.
- Generate README, setup guide, API documentation and changelog entries.
- Perform dependency and security checks.
- Identify secrets and prevent them from being copied into logs or cloud prompts.
- Support common programming languages and project types without claiming every framework is supported.
- Offer a beginner-friendly explanation mode and an advanced developer mode.
- Keep generated code modular, maintainable and consistent with the project's existing conventions.

**Safety and correctness requirements:**

- Read-only inspection first.
- No silent project edits.
- No automatic execution of untrusted scripts.
- No unrestricted shell access from model-generated plans.
- Display commands and their purpose before asking approval.
- Test changes after approval and report exactly what ran.
- Do not claim a project builds if the build was not run.

### 9.2 NOVA EDIT — video and image editing

**Goal:** help users organize, prepare and edit their own media through a clear guided workflow.

Potential features to implement in stages:

- Import user-selected image/video/audio files.
- Show metadata, duration, dimensions, frame rate and file size.
- Create a project/timeline model.
- Trim, split, reorder and join clips.
- Crop, resize and rotate images/video.
- Add text, captions and subtitles.
- Add transitions and simple overlays.
- Adjust brightness, contrast, saturation and color presets.
- Normalize audio, trim audio and adjust levels.
- Generate subtitle drafts from speech where an available transcription engine supports the language.
- Add user-provided voice-over or a properly licensed synthetic voice.
- Export to selected resolution, format, frame rate and quality.
- Show estimated output size when possible.
- Provide progress, cancel, pause where supported, and clear error recovery.
- Keep originals unchanged; write exports to a user-selected output location.
- Provide presets for common aspect ratios while allowing custom values.
- Maintain a non-destructive edit history or project file.

**Implementation boundaries:**

- FFmpeg may be used as an optional media engine if discovered and version-checked.
- NOVA should explain when FFmpeg or another external editor is missing.
- Do not imply NOVA has a complete professional nonlinear editor until timeline, preview, rendering and recovery are implemented and tested.
- Heavy rendering may require a capable Windows PC; do not promise it will run well on every low-end device.
- Media files should remain local unless the user explicitly chooses a cloud service.

### 9.3 NOVA BLENDER

**Goal:** provide a controlled assistant for Blender projects and 3D workflows.

Potential features:

- Detect Blender executable and version.
- Open a user-selected .blend project.
- Inspect scene, collections, objects, cameras, lights, materials and render settings.
- Explain scene structure in beginner-friendly language.
- Generate Blender Python scripts for requested tasks.
- Show script text and a preview/summary before execution.
- Validate scripts and restrict project/file paths.
- Require explicit approval before running scripts that modify a scene or write files.
- Create a backup copy before major modifications.
- Add or modify basic objects, materials, lighting, cameras and animation through approved scripts.
- Configure render engine, resolution, samples and output path.
- Start renders with progress and cancellation when Blender supports it.
- Capture logs and explain common errors.
- Distinguish “script generated”, “script executed”, “scene saved” and “render completed”.

**Boundaries:**

- Blender must be installed separately.
- The module must report the detected version and missing components.
- Do not claim that a scene or render exists until Blender actually produced it.
- Full GUI interaction and heavy rendering require real Windows verification and suitable hardware.

### 9.4 Persona Studio

- Multiple selectable original characters/personas.
- NOVA Original remains the default white bear.
- Starter personas can include a youthful web-themed hero, a dark detective hero, Genius, Robot, Shadow, Hero, Assistant, Funny and Professor, each with original names/designs where required by licensing.
- Custom persona creation without an arbitrary small fixed count, subject to reasonable storage/resource limits.
- Per-persona description, response style, language behavior, linked voice and visual asset.
- Custom images/animations only from user-owned or properly licensed assets.
- Preview before activation.
- Import/export, duplicate, reset and delete custom personas.
- Persona instructions never grant permissions or bypass safety controls.

### 9.5 Voice Studio

- Real installed-voice discovery.
- Arabic and English selection, with clear indication of which voices are installed.
- Independent active voice and persona-linked voice modes.
- Test phrase and preview playback.
- Rate, volume and any genuinely supported voice controls.
- DSP processing only when it is stable, measurable and connected to the real audio output.
- Optional future TTS providers through real adapters, with explicit provider status and user consent.
- Save, duplicate, reset, import/export and delete custom profiles.
- Preview interruption and cleanup.
- Clear distinction between a profile preset and a genuinely different voice model.

### 9.6 Unified workspace

Suggested high-level navigation:

- HOME
- ASSISTANT
- PLAY
- CODE
- EDIT
- BLENDER
- PERSONAS
- VOICE STUDIO
- SETTINGS

This is a proposed navigation structure. It should be integrated without making the home screen crowded or removing the floating companion.

## 10. Recommended implementation sequence

Do not implement every large module in one uncontrolled change. Work in small milestones, each with a source backup, branch, tests and changelog.

### Milestone A — Repository baseline and source preservation

1. Add the full 6.1.2 WIP source tree.
2. Preserve the original archive and record its SHA-256.
3. Add this master document.
4. Add a clean repository README and .gitignore.
5. Confirm secrets, local memory, logs, caches and build artifacts are excluded.
6. Create a baseline branch/tag and record the exact source commit.

### Milestone B — 6.1.3 Persona and Voice repairs

1. Fix active voice profile precedence.
2. Wire language-specific voice selection.
3. Decide which profile fields System.Speech can actually support.
4. Connect DSP only after a safe real-audio processing design and tests exist.
5. Add real persona starter objects or correct all UI/documentation claims.
6. Implement Persona Studio and Voice Studio interfaces.
7. Add voice preview and reliable STOP/cancellation.
8. Add migration, import collision and dangling-reference tests.
9. Verify Arabic and English on actual Windows voices.

### Milestone C — Windows stability and release pipeline

1. Run Linux/unit tests in CI.
2. Run Windows-specific integration tests on a Windows runner where safe.
3. Build EXE and run packaged self-test.
4. Build portable ZIP and checksums.
5. Install Inno Setup explicitly or document why installer is unavailable.
6. Test installer/uninstaller and data retention.
7. Record the build commit and artifacts.

### Milestone D — NOVA CODE

1. Project import and read-only explorer.
2. Project map and code search.
3. Patch preview and approval.
4. Backups and rollback.
5. Approved test runner.
6. Documentation/security reports.
7. Multi-language project fixtures and regression suite.

### Milestone E — NOVA EDIT

1. FFmpeg discovery/version check.
2. Media metadata and project model.
3. Basic trim/split/merge.
4. Preview and progress/cancel.
5. Captions, audio and image adjustments.
6. Export presets and recovery.
7. Real media integration tests.

### Milestone F — NOVA BLENDER

1. Blender detection and version check.
2. Read-only scene inspection.
3. Script generation and preview.
4. Approval-gated execution and backups.
5. Basic scene/material/light/camera operations.
6. Render configuration and progress.
7. Real Blender integration tests.

### Milestone G — Unified experience and release 7.x

1. Integrate modules into one consistent workspace.
2. Unify permissions, notifications, progress, cancellation and logs.
3. Preserve the floating bear and portal.
4. Add performance settings for lower-end PCs.
5. Complete documentation, accessibility and localization.
6. Run full regression, security and Windows release checks.
7. Publish a release only after evidence is recorded.

Version numbers above are a proposed roadmap, not a promise that a release already exists.

## 11. Development rules for every future change

Every task given to Claude, a contributor or an automated coding agent must follow these rules:

1. Inspect the actual current repository before editing.
2. Identify the current branch, commit and working-tree state.
3. Create a feature branch; never overwrite the only source copy.
4. Read the relevant implementation, tests, settings and docs first.
5. Preserve working features and backward compatibility unless a change is explicitly approved.
6. Make the smallest coherent change that solves the task.
7. Do not add fake UI controls or placeholder success messages.
8. Add tests for the behavior and for relevant failure cases.
9. Run the tests that can actually run in the available environment.
10. State tests that could not run and why.
11. Update `CHANGELOG.md`, this master record and user-facing documentation.
12. Review the complete diff for accidental deletions, secrets, unrelated formatting and broken imports.
13. Produce a complete source archive when a milestone is delivered.
14. Never claim Windows, Blender, FFmpeg, audio hardware or a real model was tested unless it actually was.
15. Report changed files, new dependencies, migration effects, known issues and exact next steps.

## 12. GitHub collaboration and source hygiene

- Keep the repository private unless the owner explicitly chooses otherwise.
- Use separate feature branches for separate contributors/tasks.
- Use pull requests for review and merge.
- Do not share GitHub passwords, personal access tokens, Claude credentials or API keys.
- Do not commit `.env`, `.env.local`, real API keys, personal logs, local memory, private media, machine-specific settings, build folders, virtual environments or generated caches.
- Keep `.env.example` limited to placeholder variable names and safe examples.
- Use GitHub Secrets for CI secrets only when a workflow genuinely requires them.
- Record source ZIP checksum and release commit for traceability.
- Do not commit generated EXE installers unless there is an explicit release-artifact policy; GitHub Actions artifacts/releases are generally more suitable.

## 13. Immediate next actions

The repository currently needs its source baseline. Recommended next sequence:

1. Upload/extract the audited `NOVA-6.1.2-wip.zip` source tree into `momoh-lang/Nova-windows`.
2. Add this file as `NOVA_PROJECT_MASTER_PLAN.md` (or keep it at the repository root under this exact name).
3. Commit the baseline with a clear message such as `docs: add NOVA master project record`.
4. Create a branch named `fix/persona-voice-routing`.
5. Start Milestone B with the voice-selection routing bug, then proceed through the remaining Persona/Voice repairs.

## 14. Audit conclusion

NOVA 6.1.2 WIP is a substantial Windows desktop assistant codebase with assistant orchestration, computer tools, safety controls, memory, audio, character/portal systems, AI provider boundaries, game-assistant foundations, tests and packaging configuration.

It is **not yet** a finished multi-persona studio, a complete voice studio, a professional video editor, a project-scale coding agent, a Blender controller, or a verified Windows installer release.

The most important immediate technical work is the Persona/Voice gap: fix the voice routing mismatch, connect or honestly limit the DSP settings, create actual persona objects and user-facing studios, and verify real speech on Windows. After that, preserve the source baseline and proceed module by module.

**This document is a living record. Update its status labels only when code, tests or real environment evidence justify the change.**


## 15. Historical implementation record from the source CHANGELOG

This section preserves the main delivery history recorded in the audited archive. These are historical project-log statements, not fresh Windows verification.

### Phase 4.5 / 4.5.1 — execution safety and reliability foundation

The archived changelog records the following work:

- Whole-plan preflight before execution, so a multi-step command is not partly executed before a later step is rejected.
- Confirmation checks moved ahead of plan execution.
- Settings parsing hardened against invalid boolean and numeric values.
- Corrupt settings files receive backup handling; settings writes became atomic.
- Secret redaction expanded to traceback formatting.
- File-path normalization and protected-folder checks hardened against traversal and incorrect prefix matching.
- Terminal typing/Enter paths received additional shell-like command protections and confirmations.
- Plan context is updated while building a multi-step plan, improving pronoun handling within a request.
- A microphone-active guard was added to reduce duplicate microphone workers after cancellation.
- Game Assistant process-inspection failures were changed to fail closed; anti-cheat detection is described as approximate.
- STOP handling was expanded: Escape watcher, chunked typing, cancellation of queued work, confirmation-dialog closure, process termination for cancellable commands, and more truthful stop reporting.
- Saved window position handling was improved for disconnected/moved monitors.
- Tool registry metadata includes validation, natural-language callability, interruptibility and optional dependency requirements.
- The AI planner is not given the general-purpose `run_command` tool; dangerous command paths remain restricted to guarded programmatic use.
- Logging defaults were tightened to avoid recording search text, links, paths and typed content.
- Environment-file parsing supports comments, BOM, quoted values and placeholder rejection.
- Screen Awareness gained a visible enabled indicator and capture notification; OCR has its own opt-in setting.
- Settings schema versioning and migrations were added without enabling permissions automatically.
- Startup recovery, single-instance behavior, fallback data paths and Windows script/package checks were improved.
- A green completion check was added to the companion after successful execution.
- Test mode was added so unit tests cannot perform real system operations.

### v5.0.0 — companion lifecycle, memory and packaging foundation

The changelog records:

- A companion lifecycle with visible, successful-completion, portal-entry, hidden and re-emergence states.
- Portal activation only after a successful completed execution outcome; failure, cancellation, conversation-only replies and unclear requests should not trigger the portal.
- A code-rendered purple bear/portal visual identity.
- Optional persistent local memory, disabled by default, with remember/list/forget operations and sensitive-pattern rejection.
- Optional Windows startup integration through the current-user Run registry key.
- Packaged/portable path handling and separated user-data locations.
- PyInstaller and Inno Setup configuration, portable ZIP creation, SHA-256 and release verification tools.
- Version/self-test command-line support.
- The release log explicitly said that no final EXE, installer or real portable release had been built in that development environment.

### v5.0.1 — first Windows feedback fixes

The changelog records fixes prompted by a real Windows run:

- Package test logic stopped mistaking build virtual-environment files for bundled model files.
- A ZIP-path test was adjusted for Windows path normalization behavior.
- A process timeout comparison was fixed for Windows timer resolution.
- Icon tests were changed to compare decoded pixels rather than compressed PNG bytes across Python/zlib implementations.
- Icon generation now avoids unnecessary regeneration.
- PySide6-Essentials was used instead of the full PySide6 package to reduce packaged size.
- The log reports successful dependency installation on Python 3.12 and unit-test coverage on Python 3.14 for that historical point, while noting platform-specific limitations.

### v5.1.0 — procedural 3D-style bear and Egyptian Arabic commands

The changelog records:

- A code-drawn articulated bear with body joints, perspective, depth ordering and lighting.
- State-specific motion for listening, thinking, executing, speaking, error, sleeping, completion and dragging.
- A smaller default companion size and adjusted minimum size.
- Egyptian Arabic command synonyms and colloquial prefixes.
- A fallback to the older renderer if the new renderer fails.
- Windows visual appearance and motion smoothness remained unverified in the corresponding Linux development environment.

### v5.2.0 — multi-command execution and installed-app/game discovery

The changelog records:

- Splitting multi-command requests only at known command verbs, to avoid incorrectly splitting search phrases.
- Installed-app discovery through Start Menu/Desktop shortcuts and Steam/Epic library metadata.
- Arabic phonetic matching for some game/app names.
- Confirmation prompts for selected permissions that are off by default.
- Whole-plan rejection when a required permission is unavailable and not approved.
- The log notes that actual Start Menu paths and Steam/Epic launch behavior still required Windows verification.

### v5.3.0 — bear redesign based on the requested visual identity

The changelog records:

- A white chibi-style bear with large purple eyes, pink cheeks, purple glowing headphones, dark NOVA hoodie, purple paw pads and floating shadow.
- Distinct state poses/expressions in the procedural renderer.
- Optional transparent sprite images for users who want image-based character assets.
- Preservation of assistant command parsing, permissions, settings and search behavior.
- Visual appearance inside the real Windows transparent window remained unverified at that point.

### v5.4.0 — pre-rendered animated sprite sequences

The changelog records:

- Pre-rendered transparent sprite sequences for idle, listening, thinking, executing, speaking, error, sleeping, celebration and walking.
- Smooth frame blending and looping behavior.
- A fallback to the procedural bear if sprite assets are missing or invalid.
- Manifest size/path/frame limits for sprite loading.
- Timer suspension while the companion is hidden.
- A window minimum-size regression fix.
- The project log explicitly distinguishes pre-rendered animation from a live 3D model.
- Real Windows rendering and visual integration tests were still pending.

### v5.5.0 — reference-image bear mode

The changelog records:

- A transparent PNG cutout of the requested reference bear as the default visual mode.
- Motion transforms applied to the still image, with state icons and portal behavior.
- The reference image does not itself change facial expression; face details remain fixed while movement/icons communicate state.
- Three selectable visual modes: reference image, pre-rendered 3D-style sprites and procedural code-drawn bear.
- A sprite import tool for user-provided character images.
- Windows visual quality, transparency edges and animation smoothness remained to be checked.

### v6.0.0 — stability, identity and low-performance mode

The changelog records:

- Version metadata alignment to 6.0.0.
- A low-performance mode intended to reduce bear/portal update cadence from roughly 60 to roughly 30 FPS.
- Preservation of the bear and portal while reducing animation work.
- Safe migration of older settings without automatically changing permissions, memory or audio.
- Windows packaging and actual UI/audio validation remained pending.

### v6.0.1 — hardening

The changelog records:

- Windows application launching changed away from `shell=True` toward argv-based launching.
- Bounded retry and cooperative cancellation checks for optional OpenAI planning.
- AssistantBridge shutdown improvements for confirmation waits and worker joins.
- Cooperative voice-thread shutdown rather than forced termination.
- Event-based microphone test cancellation.
- Windows DPAPI protection for persistent memory where available, with backward-compatible reads.
- Optional Windows Credential Manager/keyring dependency and PyInstaller hidden import.

### v6.0.2 — Ollama provider

The changelog records:

- Optional local Ollama provider for free-form planning without an API key.
- Local rules retained as the offline default.
- Ollama endpoint restriction to localhost-oriented settings.
- Provider failure handling and regression tests.

### v6.0.3 — Ollama model selection and URL validation

The changelog records:

- Separate configurable Ollama model selection, with `llama3` as the documented default.
- Separation of OpenAI and Ollama model settings.
- Strict URL parsing instead of prefix-only validation.
- Arabic messaging for missing local models.
- Runtime, README and installer version metadata synchronization.

### v6.0.4 RC — network hardening and release documentation

The changelog records:

- Strict Ollama localhost/127.0.0.1 URL validation on the standard port.
- HTTP redirects disabled for Ollama requests.
- Regression tests for redirects, malicious URL forms, invalid ports, missing models and provider failures.
- Windows executable version metadata.
- Security audit, known-issues list and Windows release guide.
- The release remained a source-only release candidate without a verified Windows binary in the archive.

### v6.1 — Milestone 1: Persona and Voice architecture

The changelog records:

- PersonaManager and NOVA Original default persona.
- Custom persona persistence and validation.
- VoiceProfileManager with legacy Windows Arabic/English profiles and themed profile presets.
- Persona style prompt routing that must not change permissions or execution tools.
- Voice profile routing into Windows TTS for the supported fields.
- Context-menu selection of personas and voice profiles.
- Ollama default model routing correction.
- Architecture roadmap and Windows GitHub Actions workflow.
- Explicitly planned, not completed: NOVA CODE, NOVA EDIT and NOVA BLENDER.

The source-level audit in Sections 5–6 explains why the Persona/Voice milestone still needs integration work before it should be called a finished studio experience.


## 16. Source archive integrity and repository import status

- Source archive: `NOVA-6.1.2-wip.zip`
- Archive size: 5,833,365 bytes.
- ZIP entries: 211 (including directory entries).
- Uncompressed content size: 6,518,089 bytes.
- SHA-256: `b476359b0532fa7988bcc83814b7db87db3ec41cfa0b7e9814129101c8cb89ed`.
- The archive includes a safe `.env.example` containing an empty `OPENAI_API_KEY` placeholder, not an actual key.
- The archive's own `.gitignore` excludes `.env`, logs, settings, screenshots, caches, build output and model folders. The repository root also has a protective `.gitignore`.

**Repository import status at this update:** the master plan, root README and root `.gitignore` are committed. The full source tree is **not yet committed**. The available GitHub connection can create text files and Git objects, but it does not expose a binary-archive upload/push operation for transferring the mounted ZIP directly. I will not claim the source was uploaded or create fake placeholder source files. The ZIP remains available as the audited source archive and can be imported by extracting it locally or uploading its extracted contents through GitHub's web interface.

Before source import, compare the ZIP SHA-256 above with the file being imported. Extract the inner `NOVA/` directory contents into the repository root, then verify that `app/`, `assets/`, `tests/`, `packaging/`, `.github/`, `run_nova.bat`, `run_tests.py`, `requirements.txt`, and the project documentation are present. Review ignored/private files before committing.


---

## 18. Source extraction completion — 17 December 2026

**Status: SUCCESS — source archive extracted and committed to the private GitHub repository.**

- Workflow: `.github/workflows/extract-source.yml`
- Successful GitHub Actions run: [run #2](https://github.com/momoh-lang/Nova-windows/actions/runs/49924375627)
- Trigger: `workflow_dispatch`
- Workflow revision used: `3c2763e718c68a6b46b3ae7c1b3df33e11661d51` (the rebase-before-push fix).
- Job result: `success`; extraction and commit/push steps both completed successfully.
- Source archive retained in repository: `NOVA-6.1.2-wip.zip` (5,833,365 bytes).
- Extracted source is at the repository root, not nested under `NOVA/NOVA`.
- GitHub recursive tree verification: 173 tracked files and 37 directories at the time of verification (tree not truncated).
- Verified root paths include `app/`, `assets/`, `data/`, `docs/`, `packaging/`, `tests/`, and `tools/`.
- Verified memory package files include `app/memory/session.py` and `app/memory/store.py`.
- Verified root documentation includes `CHANGELOG.md`, `KNOWN_ISSUES.md`, `SECURITY_AUDIT.md`, `TEST_REPORT.md`, and `WINDOWS_RELEASE_GUIDE.md`.
- Verified `.env.example` is present. The recursive-tree scan found no paths matching the checked secret/private-key, local-environment, cache, virtual-environment, user-data, or log directory patterns.
- The archive's `.github/workflows/windows-build.yml` was intentionally excluded from the automated extraction commit because the GitHub App token used by the workflow cannot write workflow files. The repository's existing extraction workflow remains managed separately.

**Important verification boundary:** this confirms GitHub Actions extracted and pushed the source tree. It does not mean NOVA has been freshly tested on a real Windows computer, that a Windows installer/EXE has been built, or that historical test counts in `TEST_REPORT.md` have been rerun.

**Next work:** perform a source-tree and configuration review from the committed repository, compare the extracted tree against the ZIP inventory, inspect packaging/build workflow permissions, and only then begin the prioritized implementation fixes. Preserve the original source and work on a separate branch for each development phase.
