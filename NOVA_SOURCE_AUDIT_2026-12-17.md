# NOVA 6.1.2 WIP — Source Audit Notes

**Audit date:** 17 December 2026  
**Audited branch:** `main` at source-extraction completion  
**Working fixes:** `fix/voice-profile-selection`  
**Scope:** static inspection of the committed source tree and focused correction of the voice-selection path. This is not a fresh Windows runtime test.

## Confirmed repository state

- The NOVA 6.1.2 WIP archive was successfully extracted by GitHub Actions run [#2](https://github.com/momoh-lang/Nova-windows/actions/runs/49924375627).
- The source is located at the repository root. The recursive Git tree contained 173 files and 37 directories at audit time; the tree response was not truncated.
- Core folders `app/`, `assets/`, `data/`, `docs/`, `packaging/`, `tests/`, and `tools/` are present.
- `app/memory/session.py` and `app/memory/store.py` are present.
- The original ZIP remains in the repository.

## Corrections made on the working branch

### 1. Explicit voice selection was ignored when speaking replies

**Observed:** `AssistantBridge.set_voice_profile()` saved the user's selected profile to `settings.active_voice_profile_id`, but the reply worker selected `self.core.persona.voice_profile_id` first. A manually selected voice could therefore appear selected in the UI but not be used for spoken replies.

**Change:** added `VoiceProfileManager.for_reply()`; reply speech now resolves the explicit active setting first, then the active persona's default, then the manager's active profile.

**Files:** `app/voice/studio.py`, `app/ui/assistant_bridge.py`.

### 2. Language-specific voice assignments were not used by TTS

**Observed:** `VoiceProfile.voice_for(language)` and the persisted `voice_names` mapping existed, but `SpeechOutput.speak()` read only the generic `voice_name` field.

**Change:** TTS now calls `voice_for(language)` when the supplied profile supports it, preserving compatibility with simpler profile-like objects.

**File:** `app/voice/tts.py`.

### 3. Regression tests added

Added tests for:
- Explicit selected profile taking precedence over persona default.
- Persona profile fallback when the explicit ID is invalid.
- Manager-active fallback when neither ID resolves.
- English language-specific voice assignment reaching the generated System.Speech script.

**File:** `tests/unit/test_personas_and_voice.py`.

**Verification status:** tests have been authored but have not yet been executed in this environment. Do not describe them as passing until a test run completes.

## Remaining findings — not changed in this pass

### P1 — Voice DSP settings are not connected to actual speech output

`VoiceProfile` stores pitch, register, timbre, expressiveness, stability, and effects. `app/voice/dsp.py` contains processing functions, but the current TTS path calls System.Speech `Speak()` directly and does not render/process/play a WAV through the DSP pipeline. At present, the connected output uses the selected Windows voice (if available), rate, and volume; the remaining identity controls are not proven to affect audible output.

**Next:** design and test a cancellable WAV-render → DSP → playback pipeline, or clearly disable/label unsupported controls until it exists.

### P1 — Persona Studio and Voice Studio are not complete user-facing studios

The managers support persistence and several data operations, but the current NOVA context menu exposes profile/persona selection only. There is no complete UI workflow for creating, editing, previewing, importing/exporting, or managing these profiles.

**Next:** implement focused studio dialogs after the speech engine behavior is reliable.

### P1 — No Windows build workflow is currently present in the extracted repository

The extraction process intentionally excluded `.github/workflows/windows-build.yml` because the extraction token could not write workflow files. The repository currently contains the extraction workflow; a verified Windows build workflow still needs to be added separately. `build_windows.bat`, PyInstaller spec, and Inno Setup script are present.

**Next:** add a least-privilege Windows CI workflow on a separate change, build on a Windows runner, preserve build logs and artifacts, and run the packaged app's `--selftest`. A CI build is not a substitute for testing on a real user PC.

### P2 — Version identity needs reconciliation before release

The uploaded archive is named `NOVA-6.1.2-wip.zip`, while `app/__init__.py`, `packaging/version_info.txt`, and the Inno Setup default version currently identify the app as `6.0.4`. These values are internally consistent with one another, but not with the archive's WIP label. Do not silently bump the app version until the intended release version is confirmed.

### P2 — Dependency compatibility beyond Python 3.12 remains unverified

The requirements and setup scripts explicitly mark Python 3.13/3.14 compatibility as unverified. Python 3.12 remains the conservative baseline until a Windows CI matrix demonstrates otherwise.

## Packaging path check — no defect confirmed

The earlier suspicion about `ROOT = Path(SPECPATH).resolve().parent` in `packaging/nova.spec` was rechecked against PyInstaller's official spec-file documentation. `SPECPATH` is the path prefix (directory) of the spec file; for the current invocation `packaging\\nova.spec`, taking its parent resolves to the project root. No change is warranted for this line.

## Historical test report boundary

`TEST_REPORT.md` is dated 30 November 2026 and records 366 unit tests with zero failures/errors in that historical run, plus skipped and expected-failure cases. It also lists many Windows-only behaviors and packaging steps that were not tested. This audit did not rerun that suite.

## Working rules for the next pass

1. Keep changes on a dedicated branch; do not edit `main` directly.
2. Run the new focused tests and the full unit suite in CI before merging.
3. Add Windows build automation separately and inspect its logs/artifacts.
4. Fix the TTS DSP gap before claiming multiple voice profiles sound distinctly different.
5. Build Persona Studio and Voice Studio only after the underlying behavior can be previewed and verified.
6. Keep the original archive and historical test report as evidence; never overwrite them with claims of fresh validation.
