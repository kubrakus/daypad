# AGENTS.md

Instructions for AI coding assistants working in this repository. Humans: see [CONTRIBUTING.md](CONTRIBUTING.md).

Daypad is a personal workspace app (files, encrypted vault, notes, mail/calendar on macOS, terminal and an assistant) in one window. Python server + single-file HTML/JS interface, with a native shell per platform.

## Read first

[CONTRIBUTING.md](CONTRIBUTING.md) has the project layout, run and test commands, and the platform pitfalls. Follow it.

## Hard rules

- **Never delete.** Move to the Trash, a `.trash` folder or `*.yedek-<date>` instead. This applies to code you write and to commands you run.
- **Preview, then confirm.** Any feature that moves files must preview first, run only after confirmation, log the move and support undo.
- **Every user-facing action asks first** (install, download, send email, reset settings).
- **Vault privacy:** never put the type or name of vaulted files into descriptions, notifications or category names.
- **No personal or organization data** in code, comments, tests, commit messages or docs. Use `example.com`, `C:/Users/<name>` and similar placeholders. Run a privacy scan of your diff before committing.
- **Outward-facing steps are the maintainer's decision:** changing repository visibility, pushing `v*` tags (they publish a release), code signing. Do not do these unless explicitly asked.
- Do not change global git configuration.

## Conventions

- Interface text is written in Turkish; add the English to `ui/i18n/en.json` in the same change.
- Test without touching real settings: `DUZEN_PORT=47899 DAYPAD_DATA_DIR=/tmp/dp-test python3 server.py`.
- After changing `web/`, run `cd web && npm run build` and commit `ui/r/islands.js` and `ui/vendor/`.
- Windows: the UI sees `C:/...` paths; use `_js()` when embedding values into HTML; read subprocess output with `encoding="utf-8", errors="replace"`.
