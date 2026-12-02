# Daypad

**Your whole workday in one window** — files, notes, mail, calendar, a terminal and an assistant that asks before it acts.

🇹🇷 [Türkçe README](README.tr.md)

![Daypad home screen](docs/screenshots/en/home.png)

- **Organize** — tidies your Desktop and Downloads into folders by rules, plus your own rules ("files with *invoice* in the name → this folder"). Always shows a preview first, **never deletes anything**, and every move can be undone.
- **Search** — file names, file contents (PDF, Office, text in images via OCR) and your notes. Installed apps are found too ("calc" → Calculator).
- **Vault** — personal files live in an AES-256 encrypted space. **Share mode** (⌃⇧H) hides sensitive content during screen sharing; on macOS it turns on automatically when you start sharing.
- **Notes** — Daypad notes, Apple Notes (macOS), any Markdown folder (Obsidian, Notepad++…), Notion or OneNote (Windows). Scratchpad (⌃N), AI clean-up and PDF export.
- **Mail and Calendar** — on macOS: read, reply, answer meeting invitations and join meetings without leaving Daypad. On Windows: the classic Outlook inbox and calendar subscriptions (Google, Outlook, iCloud), read-only.
- **Terminal** — built-in, with split panes (⌘D / ⌘⇧D) and snippets (⌃Space).
- **Assistant** — to-dos, morning brief, weekly summary, Turkish ↔ English translation. Any action that changes something is shown first and runs only after you confirm.
- **Add-ons** — Slack notifications and a music mini player (Spotify / Music), only if you turn them on.
- **AI is optional** — Claude Code, an Anthropic / OpenAI / Gemini API key, or a model running on your own computer (Ollama, oMLX on Apple silicon, LM Studio). The setup wizard can install Ollama for you. Everything else works without AI.
- **Languages** — Turkish and English.

<table><tr><td width="33%"><img src="docs/screenshots/en/organize.png" alt="Organize: preview before anything moves"><br><sub>Organize: preview before anything moves</sub></td><td width="33%"><img src="docs/screenshots/en/assistant.png" alt="Assistant: asks before it acts"><br><sub>Assistant: asks before it acts</sub></td><td width="33%"><img src="docs/screenshots/en/vault.png" alt="Vault: AES-256 encrypted"><br><sub>Vault: AES-256 encrypted</sub></td></tr></table>

| Platform | Status |
|---|---|
| **macOS 12+** | Full feature set. `Daypad.dmg` is for Apple silicon; on Intel Macs install with Terminal |
| **Windows 10 / 11** | Preview: organize, search, vault, notes, terminal (PowerShell), to-dos, assistant, AI. Mail (classic Outlook) and calendar subscriptions are read-only; Slack notifications and music controls are available as add-ons |
| Linux | Experimental, run from source |

### Beta features
These work and are tested automatically, but haven't seen much real-world use yet. They carry a **beta** tag in the app. If something looks wrong, please [open an issue](https://github.com/kubrakus/daypad/issues).

| Feature | Note |
|---|---|
| Notion notes | Needs your own Notion integration token |
| OneNote notes (Windows) | OneNote desktop app (Microsoft 365 / 2016); the Store version isn't supported |
| oMLX local model (macOS, Apple silicon) | Installed through its developer's Homebrew tap; macOS 15+ |
| Answering meeting invitations (macOS Mail) | The reply is sent as a standard calendar reply by email; Google Calendar, Outlook and Apple Calendar should record it |

---

## Install

### macOS
1. Download **`Daypad.dmg`** from the [Releases](https://github.com/kubrakus/daypad/releases) page (Apple silicon, macOS 12+).
2. Open it and drag **Daypad** onto the **Applications** folder.
3. Open Daypad. The first time, macOS says it *cannot verify the developer* because the app is not notarized by Apple yet: open **System Settings › Privacy & Security**, scroll down and click **Open Anyway**. macOS does not ask again.

No Python, Command Line Tools or Terminal needed: everything Daypad uses is inside the app.

#### Or install with Terminal
```bash
git clone https://github.com/kubrakus/daypad.git
cd daypad
./install.sh
```
Or download the repository as ZIP (**Code › Download ZIP**), unzip it and run `./install.sh` inside the folder.

The installer:
1. Asks for **Apple Command Line Tools** if they are missing (they provide Python and the Swift compiler). Install them, then run `./install.sh` again.
2. Copies Daypad to `~/.daypad` and builds its small helpers (text extraction / OCR, app icons, calendar).
3. Builds the app at `~/Applications/Daypad.app`.
4. Asks whether Daypad should start in the background when you log in.
5. Opens Daypad. The **welcome wizard** walks you through language, name, colors, links, AI and the apps it found on your Mac.

**⌥Space** shows or hides Daypad from anywhere. To keep it in the Dock: right-click the icon › Options › Keep in Dock.

### Windows
1. Download **`Daypad-Setup.exe`** from the [Releases](https://github.com/kubrakus/daypad/releases) page.
2. Run it. It installs for your user only and **does not need administrator rights**.
3. Windows may show **"Windows protected your PC"** (SmartScreen) because the installer is not code-signed yet: click **More info › Run anyway**.

Daypad uses Microsoft Edge WebView2, which comes with Windows 10 and 11.

---

## After installing: things you set up by hand

Daypad only reads what you allow. macOS and Windows ask for these permissions themselves; this list is here so nothing surprises you.

### macOS
| For | What to do |
|---|---|
| **Mail, Slack notifications** | System Settings › Privacy & Security › **Full Disk Access** › turn on **Daypad**. If it is not in the list, click **+** and add `~/Applications/Daypad.app`. Then quit Daypad (menu bar › Quit) and open it again. |
| **Notes, Mail, Spotify / Music, iTerm** | The first time you use them, macOS asks *"Daypad wants to control …"* → **Allow**. If you clicked Don't Allow: System Settings › Privacy & Security › **Automation** › Daypad. |
| **Calendar** | The first time, *"Daypad Takvim"* asks for calendar access → **Allow**. Later: Privacy & Security › **Calendars**. |
| **Notifications** | Allow Daypad notifications when asked (System Settings › Notifications › Daypad). |
| **AI (optional)** | Either install [Claude Code](https://code.claude.com/docs) and sign in once with `claude`, or open **Connections › AI** in Daypad and add an API key (stored in the macOS Keychain) or a local model address. |
| **Add-ons** | Slack, Music, Mail and Calendar can be turned on or off in **Settings › Add-ons**. |

### Windows
| For | What to do |
|---|---|
| **First launch** | If SmartScreen appears: **More info › Run anyway** (see above). |
| **Notifications** | Settings › System › Notifications › allow Daypad. |
| **AI (optional)** | **Connections › AI** in Daypad: add an API key (stored in Windows Credential Manager) or a local model address such as Ollama's `http://localhost:11434/v1`. |
| **Start with Windows** | Choose "Start at sign-in" in the installer, or add a shortcut to the Startup folder later. |

---

## Where your data lives
Nothing leaves your computer unless you turn on a feature that needs the internet: an online AI provider, Gmail, Notion, calendar subscriptions, or downloading a local AI model (Ollama, Hugging Face).

| | macOS | Windows |
|---|---|---|
| Settings, search index | `~/Library/Application Support/Daypad` | `%APPDATA%\Daypad` |
| Organized files | `~/Daypad` | `%USERPROFILE%\Daypad` |
| Notes | Apple Notes or `~/Daypad/Notlar` (Markdown files) | `%USERPROFILE%\Daypad\Notlar` (Markdown files) |
| Vault | `~/Daypad/Kasa.sparsebundle` (encrypted disk image) | `%USERPROFILE%\Daypad\Kasa.dpvault` (each file encrypted separately) |
| App | `/Applications/Daypad.app` (DMG), or `~/.daypad` and `~/Applications/Daypad.app` (Terminal install) | `%LOCALAPPDATA%\Programs\Daypad` |

## Privacy
- Daypad runs a small local server bound to `127.0.0.1`, protected by an access token. It is not reachable from other computers.
- **Nothing is deleted.** Moves are previewed and can be undone. Deleted notes go to a trash folder you can restore from.
- Before any text is sent to an AI provider, values that look like passwords or tokens are replaced with `[gizli]`. The AI never gets access to your files and cannot run commands.
- API keys are kept in the macOS Keychain or Windows Credential Manager, never in plain files.

## Uninstall
- **macOS (DMG):** drag Daypad from Applications to the Trash. Your settings stay in `~/Library/Application Support/Daypad`.
- **macOS (Terminal install):** run `~/.daypad/uninstall.sh`. It moves the app, the login item and `~/.daypad` to the Trash, and asks whether to reset your settings.
- **Windows:** Settings › Apps › Daypad › Uninstall. The uninstaller asks whether to reset your settings.
- Resetting settings never deletes them: they are moved next to the original under a `yedek` (backup) name with the date, and the welcome wizard opens again on the next start. To start over without uninstalling: Settings › Uninstall Daypad… › Reset settings.
- Your files in the Daypad folder, your notes and your vault are **never removed**.

## Translating
The interface is written in Turkish. Other languages live in `ui/i18n/<language>.json` (`"Turkish text": "translation"`). To add a language, copy `en.json`, translate the values and open a pull request.

## Building from source
- **macOS:** `./install.sh` (no extra packages; uses the system Python). To build `Daypad.dmg`: `pip install -r packaging/macos/requirements.txt`, then `packaging/macos/build.sh`. Every push builds and tests the DMG in GitHub Actions (`.github/workflows/macos.yml`).
- **Windows:** `pip install -r packaging/windows/requirements.txt`, then `python packaging/windows/desktop.py`. Every push to `main` builds and tests the Windows installer in GitHub Actions (`.github/workflows/windows.yml`).

## Contributing
See [CONTRIBUTING.md](CONTRIBUTING.md) for how to run, test and send changes.

## Author
Daypad is developed by [Kübra Kuş](https://github.com/kubrakus).

## License
[Apache License 2.0](LICENSE). You may use, change and distribute it. Any redistribution or derived work must keep the `LICENSE` and `NOTICE` files, including the attribution. Bundled third-party software is listed in `THIRD_PARTY_NOTICES.txt`.
