"""Linux uygulamasi — xdg-open, notify-send, secret-tool (libsecret), .desktop dosyalari."""
import os
import shutil
import subprocess
from pathlib import Path

from .term_posix import spawn_terminal  # noqa: F401
from .vault_win import AVAILABLE as _VAULT_OK
from .vault_win import Vault  # noqa: F401

NAME = "linux"
CAPS = {"apple_notes": False, "apple_mail": False, "apple_calendar": False, "iterm": False, "media": False,
        "vault": _VAULT_OK, "terminal": True, "screen_share_detect": False, "ocr": False, "slack_notifications": False,
        "mail": False, "calendar": True, "music": False, "slack": False}

DESKTOP_DIRS = [Path("/usr/share/applications"), Path("/usr/local/share/applications"),
                Path.home() / ".local/share/applications", Path("/var/lib/flatpak/exports/share/applications")]


def _run(args, **kw):
    return subprocess.run(args, capture_output=True, **kw)


def open_path(p):
    _run(["xdg-open", str(p)])


def reveal(p):
    _run(["xdg-open", str(Path(p).parent)])


def open_url(u):
    _run(["xdg-open", str(u)])


def open_app(path_or_name, background=False):
    p = str(path_or_name)
    if p.endswith(".desktop") and shutil.which("gtk-launch"):
        _run(["gtk-launch", Path(p).stem])
    else:
        subprocess.Popen([p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def open_settings(pane_url):
    pass


def notify(title, text, subtitle="", sound=False):
    if shutil.which("notify-send"):
        _run(["notify-send", str(title), (f"{subtitle} — " if subtitle else "") + str(text)])


def secret_set(service, account, value, label=None):
    if not shutil.which("secret-tool"):
        raise RuntimeError("secret-tool (libsecret) kurulu değil")
    r = subprocess.run(["secret-tool", "store", "--label", label or service, "service", service, "account", account or service],
                       input=value, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("anahtar kaydedilemedi")
    return True


def secret_get(service, account=None):
    if not shutil.which("secret-tool"):
        return ""
    r = _run(["secret-tool", "lookup", "service", service, "account", account or service], text=True)
    return r.stdout if r.returncode == 0 else ""


def secret_exists(service, account=None):
    return bool(secret_get(service, account))


def secret_delete(service, account=None):
    if shutil.which("secret-tool"):
        _run(["secret-tool", "clear", "service", service, "account", account or service])
    return True


def installed_apps():
    apps, seen = [], set()
    for d in DESKTOP_DIRS:
        for f in d.glob("*.desktop") if d.exists() else []:
            try:
                txt = f.read_text(errors="replace")
            except OSError:
                continue
            if "NoDisplay=true" in txt:
                continue
            name = next((ln[5:].strip() for ln in txt.splitlines() if ln.startswith("Name=")), f.stem)
            if name.lower() not in seen:
                seen.add(name.lower())
                apps.append({"name": name, "path": str(f), "uses": 0})
    return apps


def is_app(path):
    return str(path).endswith(".desktop") and os.path.exists(path)


def app_installed(name):
    return any(a["name"].lower() == name.lower() for a in installed_apps())


def app_icon(path, out, size, helper=None):
    return False


def user_full_name():
    import pwd
    try:
        return (pwd.getpwuid(os.getuid()).pw_gecos or "").split(",")[0]
    except Exception:
        return ""


def drives():
    out = []
    user = os.environ.get("USER", "")
    for base in (f"/media/{user}", f"/run/media/{user}", "/mnt"):
        try:
            out += [{"path": e.path, "label": e.name} for e in os.scandir(base) if e.is_dir()]
        except OSError:
            pass
    return out


def pick_folder(title="Klasör seç"):
    for cmd in (["zenity", "--file-selection", "--directory", "--title", title], ["kdialog", "--getexistingdirectory", str(Path.home())]):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            return r.stdout.strip() or None if r.returncode == 0 else None
        except FileNotFoundError:
            continue
    return None


def user_dirs():
    """XDG kullanici klasorleri (~/.config/user-dirs.dirs): dili Turkce olan masaustunde 'Masaüstü' vb. olabilir."""
    h = Path.home()
    out = {k: h / k for k in ("Desktop", "Downloads", "Documents")}
    keys = {"XDG_DESKTOP_DIR": "Desktop", "XDG_DOWNLOAD_DIR": "Downloads", "XDG_DOCUMENTS_DIR": "Documents"}
    try:
        cfg = Path(os.environ.get("XDG_CONFIG_HOME") or h / ".config") / "user-dirs.dirs"
        for line in cfg.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() in keys:
                v = v.strip().strip('"').replace("$HOME", str(h))
                if v and Path(v) != h:
                    out[keys[k.strip()]] = Path(v)
    except Exception:
        pass
    return out


def backup_exclude(path):
    pass
