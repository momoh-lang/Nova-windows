# NOVA 6.0.4 RC — Known Issues

These are limitations, not claims of completed functionality:

1. Windows 10/11 hardware, audio devices, PySide6 rendering, DPAPI, PyInstaller, and Inno Setup were not executable in the current Linux environment.
2. A live Ollama service and an installed model were not available here. Provider tests use controlled response objects and do not prove model quality.
3. OpenAI live connectivity, credentials, quotas, and provider-side model access were not tested. The key remains optional.
4. OCR, Vosk wake-word models, and optional Windows UI Automation dependencies remain optional and require their own installation checks.
5. NOVA PLAY remains a non-invasive co-player architecture. It does not provide autonomous gameplay, memory access, code injection, or anti-cheat bypass.
6. The installer and EXE must be built and smoke-tested on Windows; no binary is included in this source-only RC archive.
