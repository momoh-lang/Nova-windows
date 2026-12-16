# NOVA 6.0 Performance and Lifecycle Phase

## Completed slice

- Wake Word microphone-retry waits are now interruptible by its stop event;
  shutdown no longer waits through fixed retry sleeps.
- `DeviceWatcher` clears its thread reference in a `finally` block after normal
  stop or an unexpected scan exit.
- `AudioManager.shutdown()` joins the device watcher with its bounded timeout,
  so closing NOVA does not leave device polling running in the background.

## Evidence

- Added regression coverage for Wake Word cancellation latency.
- Added regression coverage for DeviceWatcher thread-reference cleanup.
- Stop/recovery unit tests pass, including the existing EscapeWatcher cases.
- Legacy audio flow, assistant core, and modules scripts pass.

## Remaining performance work

- Validate real PySide6/QThread shutdown on Windows hardware.
- Profile microphone backends and UI repaint cost on low-end Windows devices.
- Review AssistantBridge worker ownership and bounded shutdown separately from
  audio lifecycle changes.
