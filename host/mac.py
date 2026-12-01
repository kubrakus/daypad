"""macOS uygulamasi (mevcut davranis; yalnizca tek yerde toplandi)."""
import os
import subprocess
from pathlib import Path

from .term_posix import spawn_terminal  # noqa: F401
from .vault_mac import Vault  # noqa: F401  (AES-256 sifreli disk imaji)

NAME = "mac"
CAPS = {"apple_notes": True, "apple_mail": True, "apple_calendar": True, "iterm": True, "media": True,
        "vault": True, "terminal": True, "screen_share_detect": True, "ocr": True, "slack_notifications": True,
        "mail": True, "calendar": True, "music": True, "slack": True}

APP_DIRS = ("/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities",
            str(Path.home() / "Applications"))
_SECURITY = "/usr/bin/security"


def _open(*args):
    subprocess.run(["open", *map(str, args)], capture_output=True)


def open_path(p):
    _open(p)


def reveal(p):
    _open("-R", p)


def open_url(u):
    _open(u)


def open_app(path_or_name, background=False):
    _open(*(["-g"] if background else []), "-a", path_or_name)


def open_settings(pane_url):
    """pane_url: x-apple.systempreferences:... adresi."""
    _open(pane_url)


def notify(title, text, subtitle="", sound=False):
    esc = lambda s: str(s).replace("\\", "\\\\").replace('"', '\\"')
    script = f'display notification "{esc(text)}" with title "{esc(title)}"'
    if subtitle:
        script += f' subtitle "{esc(subtitle)}"'
    if sound:
        script += ' sound name "Glass"'
    subprocess.run(["osascript", "-e", script], capture_output=True, timeout=10)


# ---------------------------------------------------------------- gizli bilgiler (Anahtar Zinciri)

def secret_set(service, account, value, label=None):
    """Deger komut satirinda gorunmesin diye 'security -i' ile stdin'den, onaltilik (-X) olarak verilir."""
    hexv = value.encode("utf-8").hex()
    q = lambda s: str(s).replace("\\", "").replace('"', "")
    cmd = (f'add-generic-password -U -s "{q(service)}" -a "{q(account)}" -l "{q(label or service)}" -X {hexv}\n')
    r = subprocess.run([_SECURITY, "-i"], input=cmd, capture_output=True, text=True, timeout=15)
    if r.returncode != 0 or "error" in (r.stderr or "").lower():
        raise RuntimeError("Anahtar Zinciri'ne kaydedilemedi")
    return True


def secret_get(service, account=None):
    args = [_SECURITY, "find-generic-password", "-s", service] + (["-a", account] if account else []) + ["-w"]
    r = subprocess.run(args, capture_output=True, text=True, timeout=10)
    return r.stdout.rstrip("\n") if r.returncode == 0 else ""


def secret_exists(service, account=None):
    args = [_SECURITY, "find-generic-password", "-s", service] + (["-a", account] if account else [])
    return subprocess.run(args, capture_output=True, timeout=10).returncode == 0


def secret_delete(service, account=None):
    args = [_SECURITY, "delete-generic-password", "-s", service] + (["-a", account] if account else [])
    subprocess.run(args, capture_output=True, timeout=10)
    return True


# ---------------------------------------------------------------- uygulamalar

def installed_apps():
    paths = []
    for root in APP_DIRS:
        try:
            paths += [os.path.join(root, n) for n in os.listdir(root) if n.endswith(".app")]
        except OSError:
            pass
    counts = []
    if paths:
        r = subprocess.run(["mdls", "-raw", "-nullMarker", "0", "-name", "kMDItemUseCount", *paths],
                           capture_output=True, text=True)
        counts = r.stdout.split("\0")
    apps = []
    for i, p in enumerate(paths):
        try:
            n = int(counts[i]) if i < len(counts) and counts[i].strip() else 0
        except ValueError:
            n = 0
        apps.append({"name": os.path.basename(p)[:-4], "path": p, "uses": n})
    return apps


def is_app(path):
    return str(path).endswith(".app") and os.path.isdir(path)


def app_installed(name):
    return any(os.path.exists(os.path.join(d, f"{name}.app")) for d in APP_DIRS)


def app_icon(path, out, size, helper=None):
    """Yardimci arac (bin/appicon) uygulama simgesini PNG'ye cevirir."""
    if not is_app(path) or not helper or not Path(helper).exists():
        return False
    subprocess.run([str(helper), str(path), str(out), str(size)], capture_output=True, timeout=10)
    return Path(out).exists()


def user_full_name():
    import pwd
    try:
        return (pwd.getpwuid(os.getuid()).pw_gecos or "").strip(",")
    except Exception:
        return ""


def drives():
    """Takili diskler (/Volumes): sistem diski ve Daypad kasasi haric."""
    out = []
    try:
        for e in os.scandir("/Volumes"):
            if e.name.startswith(".") or e.name in ("DaypadKasa", "DuzenKasa") or os.path.realpath(e.path) == "/":
                continue
            out.append({"path": e.path, "label": e.name})
    except OSError:
        pass
    return out


def pick_folder(title="Klasör seç"):
    t = title.replace('"', "'")
    r = subprocess.run(["osascript", "-e", f'POSIX path of (choose folder with prompt "{t}")'],
                       capture_output=True, text=True, timeout=600)
    return r.stdout.strip().rstrip("/") or None if r.returncode == 0 else None


def user_dirs():
    """Masaustu / Indirilenler / Belgeler'in gercek yerleri."""
    h = Path.home()
    return {k: h / k for k in ("Desktop", "Downloads", "Documents")}


def backup_exclude(path):
    try:
        if Path(path).exists() and "[Excluded]" not in subprocess.run(
                ["tmutil", "isexcluded", str(path)], capture_output=True, text=True, timeout=5).stdout:
            subprocess.run(["tmutil", "addexclusion", str(path)], capture_output=True, timeout=5)
    except Exception:
        pass
