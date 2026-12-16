# NOVA for Windows

NOVA is a Python/PySide6 desktop AI companion for Windows. The project is being developed incrementally from the existing NOVA 6.1.2 WIP source archive.

> **Repository status:** documentation baseline is present. The full application source archive has not yet been imported into this repository. Do not treat this repository as a buildable release until the source tree and required assets are committed and CI has completed.

## Project record

See [NOVA Project Master Plan](NOVA_PROJECT_MASTER_PLAN.md) for:
- Audited source structure and current feature inventory.
- Implemented, partial, planned, broken and unverified status distinctions.
- Persona/Voice audit and repair backlog.
- NOVA CODE, NOVA EDIT and NOVA BLENDER requirements.
- Historical version record and staged roadmap.
- Development, security and release rules.

## Current baseline

- Audited source archive: `NOVA-6.1.2-wip.zip`
- Archive uploaded to ChatGPT: 11 December 2026
- Target platform: Windows desktop
- Main language: Python
- UI framework: PySide6
- Default companion identity: original white NOVA bear with violet portal
- Current repo default branch: `main`

## Importing the source archive

The source archive should be extracted so that the project files are at the repository root (for example `app/`, `assets/`, `tests/`, `packaging/`, `.github/`, and the project scripts). Avoid accidentally nesting the whole project under `NOVA/NOVA/`.

Before committing, inspect the extracted files and exclude:
- API keys, tokens, passwords and real `.env` files.
- Local memory, private user data, personal logs and screenshots.
- Virtual environments, caches, `__pycache__`, `.pyc`, build output and generated installers.
- Machine-specific settings and private media.

Keep safe templates such as `.env.example` only when they contain placeholders, never real secrets.

## Development rules

1. Work from a feature branch; do not overwrite the baseline.
2. Inspect the current implementation and tests before editing.
3. Make small, reviewable changes.
4. Preserve existing features and compatibility.
5. Require user approval before file writes, deletes, script execution or system actions.
6. Run relevant tests and report exactly what was and was not tested.
7. Update `CHANGELOG.md` and `NOVA_PROJECT_MASTER_PLAN.md` for milestone changes.
8. Never claim Windows, Blender, FFmpeg, audio hardware or an external model was tested unless it actually was.

## Build and verification

The project includes Windows packaging and CI configuration in the source archive, but a successful cloud build does not replace testing on a real Windows PC. The repository must contain the full source before the Windows workflow can be treated as a meaningful project build.

## License

No license is granted by this repository documentation. Add an explicit license only after the project owner decides how the source and included assets may be used.
