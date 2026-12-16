# NOVA 6.0 Stability and Visual Upgrade Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Upgrade the uploaded NOVA v5.5 source to a consistently identified NOVA 6.0 release with a tested low-performance visual mode, accurate documentation, and a source ZIP deliverable.

**Architecture:** Preserve the existing PySide6, audio, planner, safety, memory, companion, and packaging boundaries. Add one persisted `low_performance_mode` setting, use it to reduce Qt repaint frequency and portal timer work while retaining the teddy and portal interfaces, and expose it through the existing settings/context-menu paths.

**Tech Stack:** Python 3.10–3.14, PySide6, unittest, existing batch/PyInstaller/Inno Setup tooling.

**Spec:** User request for NOVA 6.0 upgrade and ZIP delivery; existing `NOVA_6_DESIGN_WORKLOG.md`.

## Global Constraints

- Preserve the existing project; do not delete working modules.
- Keep the white teddy bear, purple identity, glowing portal, and floating companion.
- Keep risky permissions disabled by default and do not introduce unchecked command execution.
- Do not claim Windows or EXE validation unless run on Windows.
- Keep optional AI, audio, OCR, and Windows dependencies gracefully degradable.

## Review Focus

- Old settings files: new performance setting must migrate safely and preserve existing values.
- Low-performance mode: portal and character timers must reduce work without breaking lifecycle callbacks.
- UI toggling: changing the setting must update live behavior and persist it.
- Version metadata: README, changelog, installer, and runtime metadata must consistently say 6.0.0.
- Delivery integrity: ZIP must contain source, tests, docs, assets, and build scripts while excluding caches and secrets.

### Task 1: Add tested low-performance mode

**Files:**
- Modify: `NOVA/app/config/settings.py`
- Modify: `NOVA/app/ui/nova_window.py`
- Test: `NOVA/tests/unit/test_settings_migration.py`
- Test: `NOVA/tests/unit/test_qt_logic_stubbed.py` or its helper checks

**Interfaces:**
- `Settings.low_performance_mode: bool`, default `False`.
- `NovaWindow` uses a 33 ms portal/repaint cadence when enabled and 16 ms otherwise.

- [ ] Write failing settings and timer-behavior tests.
- [ ] Run the focused tests and confirm they fail for the missing field/behavior.
- [ ] Implement strict parsing, persistence, migration, and live timer interval selection.
- [ ] Run focused tests and the Qt-stub checks.

### Task 2: Normalize NOVA 6.0 product metadata

**Files:**
- Modify: `NOVA/packaging/NOVA.iss`
- Modify: `NOVA/README.md`
- Modify: `NOVA/CHANGELOG.md`
- Modify: `NOVA/NOVA_6_DESIGN_WORKLOG.md`
- Modify: `NOVA/packaging/nova_launcher.py` or runtime metadata if needed

- [ ] Add a clear NOVA 6.0.0 release header and retain historical v5.x notes.
- [ ] Update installer version and user-facing build instructions.
- [ ] Document low-performance mode, tested scope, and remaining Windows-only validation.
- [ ] Run static packaging/documentation tests.

### Task 3: Full verification and ZIP delivery

**Files:**
- Modify: `NOVA/TEST_REPORT.md`
- Create: `NOVA/release/NOVA-6.0.0-source.zip`

- [ ] Run compile checks and the full existing test runner.
- [ ] Record actual results, including unavailable Windows integration checks.
- [ ] Build the source ZIP using the existing release tooling or an equivalent reproducible command.
- [ ] Inspect ZIP contents and verify no `.env`, virtualenv, cache, or compiled artifacts are included.

The completed deliverable is a source ZIP, not a claimed Windows executable.
