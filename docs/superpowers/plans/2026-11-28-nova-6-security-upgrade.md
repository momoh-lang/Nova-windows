# NOVA 6.0 Security Upgrade Plan

## Scope

This phase strengthens the existing security boundary without replacing the
tool registry, executor, backend, settings, or stop controller.

## Findings

- `Executor._offer_permissions` currently converts one broad consent into
  persistent permission changes. Consent must be scoped to the exact step and
  current run.
- `run_command` is programmatic-only, but its backend still uses `shell=True`
  and has no explicit command allowlist.
- The registry has per-tool permissions but no Safe Mode policy.
- Activity logging redacts stored entries, but audit events are not structured
  and the logger call should receive redacted text too.
- Secrets use environment/`.env` only. Secure storage should be optional and
  unavailable backends must degrade safely.

## Implementation

1. Add `safe_mode` to settings with backward-compatible migration and expose a
   registry-level `allow_in_safe_mode` policy.
2. Change denied permission approval to a one-time, exact-step approval. Do
   not mutate or persist settings during this flow.
3. Add a strict command allowlist and shell-metacharacter validation. Keep
   `run_command` programmatic-only and reject non-allowlisted commands before
   the backend is called.
4. Block shell-like text input instead of treating it as ordinary confirmable
   keyboard input.
5. Add redacted structured audit events for permission, confirmation, block,
   stop, and execution outcomes.
6. Add optional Windows secure-secret storage through `keyring` when present;
   preserve environment/`.env` compatibility and never log secret values.
7. Add focused unit tests for scoped consent, Safe Mode, command validation,
   audit redaction, secure-secret fallback, and stop behavior.

## Verification

- Run focused security tests with the existing unittest runner.
- Run the full regression suite and the three legacy script suites.
- Rebuild the source ZIP outside the source tree and verify its manifest.
- Do not claim Windows Credential Manager or an EXE build was tested on this
  Linux environment.
