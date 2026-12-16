# NOVA 6.0.0 — Visual Upgrade Worklog

## Direction approved
- Keep the white teddy-bear mascot and the signature violet portal.
- Upgrade lighting, depth, animation polish, and state feedback without changing NOVA's identity.
- Preserve the existing Python/PySide6 Windows desktop application; do not replace it with a web app.

## Changes applied in this pass
- Updated the legacy/fallback bear palette to pearl-white fur with restrained lavender details.
- Added a second portal glow layer for more depth.
- Increased portal particle count and introduced subtle orbit/pulse variation.
- Kept the existing companion lifecycle and state interfaces unchanged.
- Added a persisted low-performance mode that changes character and portal timer cadence from 16 ms to 33 ms without replacing or hiding the teddy.
- Normalized runtime and installer version metadata to 6.0.0.

## Not yet verified
- PySide6 rendering on Windows 10/11.
- Frame-rate and CPU impact on the target PC.
- Full EXE packaging and installer launch.
- Visual frame-rate measurements on a representative low-end Windows machine.

## Next implementation steps
1. Run the existing unit suite and compare results with the supplied TEST_REPORT.md.
2. Add a reduced-motion/low-performance visual setting and verify timer behavior.
3. Capture screenshots for every assistant state on Windows.
4. Build and test NOVA.exe and NOVA-Setup.exe on Windows.
