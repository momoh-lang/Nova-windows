# NOVA 6.0.4 RC — Security Audit

## Scope

This review covers the source tree, the Ollama/OpenAI provider boundary, tool execution, permissions, confirmations, STOP handling, local memory, screen/audio privacy controls, logging, and the Windows packaging configuration. It is a source and Linux test-environment review; it is not a Windows penetration test.

## Controls verified in source

- AI plans are parsed and filtered through the registered tool allowlist. The planner cannot expose the programmatic `run_command` tool to natural-language or provider-generated plans.
- Sensitive tools are classified by the safety layer and require the permission plus an action-specific confirmation. A missing confirmation callback fails closed.
- Destructive file actions use the existing protected-path checks and trash flow rather than permanent deletion.
- STOP is propagated through the assistant, executor, background bridge, audio workers, and cancellable waits where the underlying Windows operation permits it.
- API secrets are read from environment/OS-backed storage; they are not part of `settings.json` and are redacted from logs.
- Persistent memory uses the existing Windows DPAPI path when available, with backward-compatible reads for older local files.
- Screen awareness and OCR are opt-in and do not run in the background by default.
- Ollama accepts only `http://localhost:11434` or `http://127.0.0.1:11434` endpoints with no userinfo, query, fragment, or external hostname. Redirects are rejected instead of followed.

## Remaining limitations

- This environment cannot validate Windows ACLs, DPAPI behavior, microphone privacy indicators, or the real PySide6 window lifecycle.
- `run_command` remains a deliberate programmatic API for approved callers. It is guarded by the existing safety rules and confirmation flow, but a future plugin or code-integrated caller must be reviewed before being trusted.
- Ollama model availability is checked only when a request is made; NOVA does not claim a model is installed at configuration time.
- No network call to OpenAI or Ollama was made during the Linux test run.

## Release conclusion

The source-level security controls are suitable for controlled testing. Mark the release as Windows-ready only after the Windows checklist in `WINDOWS_RELEASE_GUIDE.md` has passed on clean Windows 10 and Windows 11 machines.
