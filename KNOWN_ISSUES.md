# NOVA 6.0.4 RC — Known Issues

These are limitations, not claims of completed functionality:

1. Windows 10/11 hardware, audio devices, PySide6 rendering, DPAPI, PyInstaller, and Inno Setup were not executable in the current Linux environment.
2. A live Ollama service and an installed model were not available here. Provider tests use controlled response objects and do not prove model quality.
3. OpenAI live connectivity, credentials, quotas, and provider-side model access were not tested. The key remains optional.
4. OCR, Vosk wake-word models, and optional Windows UI Automation dependencies remain optional and require their own installation checks.
5. NOVA PLAY remains a non-invasive co-player architecture. It does not provide autonomous gameplay, memory access, code injection, or anti-cheat bypass.
6. The installer and EXE must be built and smoke-tested on Windows; no binary is included in this source-only RC archive.

## Windows CI failures investigated & fixed on `fix/voice-profile-selection` (2026-12-17)

The first Windows CI run (49925248133) failed 12 of 370 tests. Root causes found and fixed on this branch:

1. **Typo auto-launch (8 tests).** On machines with a real "Google Chrome" Start Menu shortcut (like the `windows-latest` runner), a partial-containment match ("chrom" ⊂ "Google Chrome") scored 0.92 — above the 0.9 "confident" threshold — so `open chrom` silently planned `open_installed` instead of asking the typo-confirmation question. Fixed in `app/computer/installed.py`: containment now scores 0.88 (a candidate the user is asked about, never auto-launched), and `find()` defers to the known catalog spelling (`chrome`) when the query looks like a typo of a catalog app, so the clarification question is deterministic across machines. Safety gates are unchanged: nothing launches without user confirmation.
2. **Portable build path comparison (1 test).** `Path.resolve()` expands Windows 8.3 short paths (`C:\Users\RUNNER~1\...`) to the long form, so `EXE_DIR` stopped matching the literal exe folder holding `portable.flag`. Fixed in `app/utils/paths.py`: the frozen branch keeps the OS-given path form (normpath only, no resolve).
3. **Evidence archive tripped the bundle-size check (1 test).** `NOVA-6.1.2-wip.zip` (5.8 MB, preserved intentionally per audit rules) was flagged as a "bundled model". Fixed the TEST in `tests/unit/test_environment.py` to exclude that exact archive name; all model checks remain intact.
4. **Non-hermetic keyring test (1 test).** `test_optional_keyring_roundtrip_never_requires_keyring_on_linux` assumed keyring is never available — false on Windows, where it works. Fixed the TEST in `tests/unit/test_secrets_and_ai.py` to be platform-aware: asserts the graceful False path where keyring is absent, and asserts the full round-trip (store/get/delete, with cleanup) where it is present. Secure storage is never disabled or weakened.
5. **CI artifact quota hid the test report.** The "Failed to CreateArtifact: Artifact storage quota has been hit" annotation broke report uploads. The workflow should print TEST_REPORT.md into the job log and mark the artifact upload `continue-on-error` (requires a workflow-scope commit token — see PR #1 description).

## Still requiring real-Windows verification

- Full 370-test Windows CI gate re-run result after the above fixes (see PR #1 checks).
- PyInstaller/Inno Setup packaging: only fake-PE trees are covered by unit tests; no real EXE/installer was built or smoke-tested.
- Hardware audio/TTS, DPAPI secrets round-trip, and Vosk wake-word flow on physical Windows 10/11 machines.