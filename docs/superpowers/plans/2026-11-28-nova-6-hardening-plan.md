# NOVA 6.0 Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Reduce the highest verified security, privacy, and shutdown risks while preserving NOVA's existing behavior.

**Architecture:** Keep the existing Parser → Executor → ToolRegistry → Backend pipeline. Strengthen the backend boundary, add encrypted-at-rest protection where the platform supports it, and make cancellation/shutdown cooperative. No new AI provider or Game Vision implementation is included in this hardening pass.

**Tech Stack:** Python, PySide6, Windows APIs where available, existing unittest suite.

**Spec:** `NOVA_6_DESIGN_WORKLOG.md` and the independent audit delivered before this plan.

## Global Constraints

- Do not remove existing modules or features.
- Do not execute arbitrary shell commands from natural-language plans.
- Preserve backward compatibility for existing plaintext memory files by requiring explicit migration/read behavior.
- Do not claim Windows-only behavior was tested from Linux.
- Keep secrets out of logs and source code.

## Review Focus

- A malicious or malformed launch target must not reach a shell.
- Memory and secret storage must fail safely when Windows protection is unavailable.
- STOP and application shutdown must release audio and worker resources cooperatively.
- Network AI failures must not freeze the assistant or falsely report execution.
- Existing unit tests and legacy scripts must remain green.

### Task 1: Harden Windows process launching

**Files:**
- Modify: `app/computer/backend.py`
- Test: `tests/unit/test_process_and_backend_safety.py`

Replace the Windows `shell=True` launch path with a non-shell launch path while preserving catalog targets and `ms-settings:` handling.

### Task 2: Add cooperative AI cancellation and bounded retry

**Files:**
- Modify: `app/ai/llm_planner.py`
- Modify: `app/core/assistant.py`
- Test: `tests/unit/test_secrets_and_ai.py`

Add an optional stop callback to transport/planning, bounded retry for transient network failures, and preserve the current safe failure behavior.

### Task 3: Improve worker shutdown

**Files:**
- Modify: `app/ui/assistant_bridge.py`
- Modify: `app/audio/voice_controller.py`
- Modify: `app/audio/mic_test_worker.py`
- Test: `tests/unit/test_stop_and_recovery.py`

Use cooperative events, join the assistant worker, and avoid forced `QThread.terminate()` as the normal shutdown path.

### Task 4: Protect persistent memory and expose safe export behavior

**Files:**
- Modify: `app/memory/store.py`
- Modify: `app/config/secrets.py`
- Test: `tests/unit/test_companion_memory_startup.py`

Add an optional Windows DPAPI-backed envelope for memory storage with a safe plaintext compatibility path, without silently destroying old data.

### Task 5: Run regression verification and update documentation

**Files:**
- Modify: `CHANGELOG.md`
- Modify: `TEST_REPORT.md` only if a fresh report command is intentionally run

Run the existing unit and legacy suites. Windows-only checks remain explicitly unverified unless a Windows runner is available.
