# Contributing to Daypad

Thanks for helping. Bug reports, translations and pull requests are all welcome.

- **Bugs and ideas:** [open an issue](https://github.com/kubrakus/daypad/issues). Features marked **beta** in the app especially need real-world reports.
- **Code:** fork, create a branch, open a pull request against `main`. GitHub Actions builds and tests macOS and Windows on every push.

## Principles

These are product rules, not style preferences. A change that breaks one of them will not be merged.

1. **Nothing is ever deleted.** Instead of deleting, move to the Trash, to a `.trash` folder, or next to the original as `*.yedek-<date>`.
2. **Preview before moving.** Every operation that moves files shows a preview first and runs only after the user confirms. Every move is logged and can be undone.
3. **Every action asks first.** Installing, downloading, sending email, resetting settings: the interface shows a confirmation dialog before doing it.
4. **The vault does not leak.** The type or name of files that go into the vault never appears in descriptions, notifications or category names.
5. **No personal or organization data in the package.** Code, comments, tests, commit messages and docs never contain real email addresses, user names, home directory paths or the name of any employer or organization. Use placeholders such as `example.com` or `C:/Users/<name>`.

## Run it

| | |
|---|---|
| Run from source | `python3 server.py` (opens on `http://127.0.0.1:47821`, token protected) |
| Isolated test run | `DUZEN_PORT=47899 DAYPAD_DATA_DIR=/tmp/dp-test python3 server.py` (does not touch your real settings) |
| macOS app from source | `./install.sh` (installs to `~/.daypad`, needs Apple Command Line Tools) |
| macOS DMG | `pip install -r packaging/macos/requirements.txt`, then `packaging/macos/build.sh` |
| Windows | `pip install -r packaging/windows/requirements.txt`, then `python packaging/windows/desktop.py` |
| Windows smoke test | `python packaging/windows/smoke_test.py` |
| React parts | `cd web && npm ci && npm run build` |

The macOS build needs no third-party Python packages; it uses the system Python. The DMG and the Windows installer embed their own Python with PyInstaller.

## Project layout

| Path | What it is |
|---|---|
| `server.py` | Local HTTP server (127.0.0.1:47821, token protected). All `/api/*` endpoints. |
| `duzen.py` | Core: settings (`DATA_DIR/settings.json`), rules, `build_plan` (move preview), `apply_moves` / `undo_batch`, vault, index (SQLite, WAL). |
| `host/` | OS-specific parts: `mac.py`, `win.py`, `linux.py` (folders, disks, folder picker, credential store), `vault_*`, `term_*`. |
| `ui/app.html` | The whole interface (one file, plain JS). `ui/i18n/en.json` is the translation dictionary (`exact` + `patterns`). |
| `web/` | Gradual move to React (Vite + React 18 + TS). Output is `ui/r/islands.js`; React loads from `ui/vendor/`. `window.DaypadIslands.mount(name, box, props)`; if it fails to load, `app.html` falls back to its own code. First part: `islands/Folders.tsx`. |
| `notestore.py` | Notes backend: daypad · apple · folder (Markdown) · notion (`notion.py`) · onenote (`onenote.py`, Windows COM). |
| `maildb.py` / `gmail.py` | Mail: on macOS reads Mail.app's local database and sends through Mail; or the Gmail API. `invite.py`: reads calendar invitations and builds `METHOD:REPLY` answers. |
| `localai.py` | Local AI: Ollama (installed with winget/brew), oMLX (Apple silicon, Homebrew tap), LM Studio/MLX detection, model downloads. |
| `launcher.py`, `aiproviders.py` | Shortcuts and AI providers (Claude Code CLI, Anthropic/OpenAI/Gemini keys, OpenAI-compatible local servers). |
| `helpers/*.swift` | macOS app shell (`app.swift`: window, PDF export, starts the server), OCR, icons, calendar. `daypad-icon.png` / `daypad.ico`: default app icon. |
| `packaging/macos/` | `build.sh` (DMG with embedded Python), `server_main.py` (embedded server entry point). |
| `packaging/windows/` | `desktop.py` (pywebview window), `winicon.py` (avatar app icon), `installer.iss` (Inno Setup), `smoke_test.py` (CI). |
| `install.sh` / `install-app.sh` / `uninstall.sh` | macOS install from source (`~/.daypad`), app build + login item, uninstall (moves to the Trash). |
| `.github/workflows/` | `macos.yml`: DMG build + packaged server test. `windows.yml`: React source = output check, smoke test, PyInstaller, Inno Setup. A `v*` tag publishes both to Releases. |

## Things to know

- **React:** after `npm run build`, commit both `ui/r/islands.js` and `ui/vendor/`. CI rebuilds from source and fails if the output differs. The output is not minified, so it stays reviewable.
- **Each React part must look exactly like the code it replaces.** Move one part per pull request.
- **Translations:** the interface is written in Turkish. Add the English for every new Turkish string to `ui/i18n/en.json`; strings with values go into `patterns` with `{0}` placeholders.
- **Windows paths:** the interface always sees `C:/...`; conversion happens at the server boundary. When embedding values into HTML use `_js()` so backslashes survive.
- **Windows subprocesses:** read output with `encoding="utf-8", errors="replace"`, otherwise Turkish characters break.
- **UI checks:** screenshots with playwright-core. The page's CSP blocks `waitForFunction`; poll with `evaluate`.
- **Privacy scan before committing:** search your changes for personal data and organization names. Keep your word list outside the repository, for example in `.git/info/privacy-words`, and run `git grep -niPf .git/info/privacy-words`.

## Pull request checklist

- [ ] The principles above still hold.
- [ ] New interface text has an English translation.
- [ ] React output rebuilt and committed (if `web/` changed).
- [ ] macOS and Windows checks are green.
- [ ] No personal or organization data (see the privacy scan).

## Open work

1. **React migration**, one part at a time: rest of Settings · welcome wizard · Connections + AI · Notes · Vault · History · Files · Home · Organize · dialogs + ⌘K · assistant/terminal, then removing the old code.
2. **Verify beta features** in real use, especially that invitation replies sent through Mail.app are recorded by Google Calendar (Mail attaches the `.ics` file).
3. **Windows context menu:** pywebview only enables the right-click menu in debug mode; Daypad may need its own.
4. **Code signing** (Windows SmartScreen, macOS Gatekeeper): needs paid certificates; maintainer decision.

## License

By contributing you agree that your contribution is licensed under the [Apache License 2.0](LICENSE).
