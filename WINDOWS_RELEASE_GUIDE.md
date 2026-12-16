# NOVA 6.0.4 RC — Windows Build and Installation Guide

## Build on a clean Windows 10/11 machine

1. Install 64-bit Python 3.12 (3.10–3.14 are accepted by the scripts) and Inno Setup 6.
2. Extract the complete source ZIP to a normal writable folder.
3. Open Command Prompt in the NOVA folder and run:

   ```bat
   build_windows.bat
   ```

   The script creates the build environment, installs dependencies, runs tests, builds `dist\NOVA\NOVA.exe`, runs the packaged self-test, creates `release\NOVA-Portable.zip`, and invokes Inno Setup when installed.

4. Verify the release:

   ```bat
   python tools\verify_release.py --require-installer
   python tools\release_checksums.py --verify
   ```

5. Verify the executable version in Explorer or with a Windows file-version tool. It should report `6.0.4.0`.

## First run

- Start NOVA with commands disabled and microphone privacy enabled.
- Confirm the teddy window, tray menu, settings persistence, STOP button, and clean exit.
- Enable audio only after selecting and testing the intended microphone.
- For Ollama, install Ollama separately, run `ollama pull llama3` (or configure another installed model), then select the local provider. NOVA does not install or silently download models.
- For OpenAI, place the key in the user `.env` location described in `README.md`; never put it in source, settings, or logs.

## Troubleshooting

- Missing optional dependency: run `check_setup.bat` and follow the reported package name.
- Ollama unavailable: confirm the Ollama service is running on `127.0.0.1:11434` and that the configured model exists.
- Microphone failure: use the Settings microphone test, check Windows privacy permissions, and keep Privacy Mode enabled when not in use.
- Installer unavailable: install Inno Setup 6, then rerun `build_windows.bat`.
- Never use `/skiptests` for a release candidate unless the skipped test result is recorded in the release report.
