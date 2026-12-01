"""Windows uygulamasi — yalnizca standart kutuphane (ctypes, winreg, os.startfile).

  * Gizli bilgiler: Windows Kimlik Bilgisi Yoneticisi (Credential Manager, CredWrite/CredRead)
  * Bildirim: Windows bildirimi (PowerShell + Windows.UI.Notifications)
  * Uygulamalar: Baslat menusu kisayollari (.lnk)
"""
import ctypes
import os
import subprocess
from ctypes import wintypes
from pathlib import Path

from .term_win import AVAILABLE as _TERM_OK
from .term_win import spawn_terminal  # noqa: F401
from .vault_win import AVAILABLE as _VAULT_OK
from .vault_win import Vault  # noqa: F401  (Daypad'in kendi sifreli kasasi)

def _outlook_ok():
    """Klasik Outlook kurulu mu (COM sinifi kayitli + pywin32 var)? Outlook'u baslatmaz."""
    try:
        import importlib.util
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Outlook.Application\CLSID"):
            pass
        return importlib.util.find_spec("win32com") is not None
    except Exception:
        return False


def _smtc_ok():
    try:
        import importlib.util
        return importlib.util.find_spec("winrt.windows.media.control") is not None
    except Exception:
        return False


NAME = "win"
CAPS = {"apple_notes": False, "apple_mail": False, "apple_calendar": False, "iterm": False, "media": False,
        "vault": _VAULT_OK, "terminal": _TERM_OK, "screen_share_detect": False, "ocr": False, "slack_notifications": False,
        # Windows karsiliklari: Outlook (klasik), takvim aboneligi (.ics), Slack'in Windows bildirimleri, ortak medya kontrolleri
        "mail": _outlook_ok(), "calendar": True, "music": _smtc_ok(), "slack": True}

CREATE_NO_WINDOW = 0x08000000
START_MENUS = [Path(os.environ.get("ProgramData", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
               Path(os.environ.get("APPDATA", str(Path.home() / "AppData/Roaming"))) / r"Microsoft\Windows\Start Menu\Programs"]


def _run(args, **kw):
    return subprocess.run(args, capture_output=True, creationflags=CREATE_NO_WINDOW, **kw)


def open_path(p):
    os.startfile(str(p))  # noqa: S606 — kullanicinin sectigi dosya, varsayilan uygulamada


def reveal(p):
    _run(["explorer", "/select,", str(Path(p))])


def open_url(u):
    os.startfile(str(u))  # http(s), slack:, spotify: ... kayitli protokol isleyicisiyle acilir


def open_app(path_or_name, background=False):
    p = str(path_or_name)
    if os.path.exists(p):
        os.startfile(p)
        return
    for a in installed_apps():
        if a["name"].lower() == p.lower():
            os.startfile(a["path"])
            return
    raise FileNotFoundError(f"uygulama bulunamadı: {p}")


def open_settings(pane_url):
    """pane_url: ms-settings:privacy-... gibi bir adres."""
    os.startfile(pane_url)


_PS_TOAST = r'''
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$t = [System.Security.SecurityElement]::Escape($env:DP_TITLE)
$b = [System.Security.SecurityElement]::Escape($env:DP_TEXT)
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml("<toast><visual><binding template='ToastGeneric'><text>$t</text><text>$b</text></binding></visual></toast>")
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Daypad').Show([Windows.UI.Notifications.ToastNotification]::new($x))
'''


def notify(title, text, subtitle="", sound=False):
    # metin komut satirina degil ortam degiskenine konur (tirnak/enjeksiyon sorunu olmasin)
    env = dict(os.environ, DP_TITLE=str(title), DP_TEXT=(f"{subtitle} — " if subtitle else "") + str(text))
    try:
        _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_TOAST], env=env, timeout=15)
    except Exception:
        pass


# ---------------------------------------------------------------- gizli bilgiler (Credential Manager)

class _CRED(ctypes.Structure):
    _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR)]


_CRED_TYPE_GENERIC, _CRED_PERSIST_LOCAL_MACHINE = 1, 2


def _adv():
    a = ctypes.WinDLL("advapi32", use_last_error=True)
    a.CredWriteW.argtypes = [ctypes.POINTER(_CRED), wintypes.DWORD]
    a.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_CRED))]
    a.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    a.CredFree.argtypes = [ctypes.c_void_p]
    return a


def _target(service, account):
    return f"{service}/{account}" if account else service


def secret_set(service, account, value, label=None):
    blob = value.encode("utf-16-le")
    buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    c = _CRED(Type=_CRED_TYPE_GENERIC, TargetName=_target(service, account), Comment=label or service,
              CredentialBlobSize=len(blob), CredentialBlob=ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)),
              Persist=_CRED_PERSIST_LOCAL_MACHINE, UserName=account or service)
    if not _adv().CredWriteW(ctypes.byref(c), 0):
        raise RuntimeError("Kimlik Bilgisi Yöneticisi'ne kaydedilemedi")
    return True


def secret_get(service, account=None):
    adv, p = _adv(), ctypes.POINTER(_CRED)()
    if not adv.CredReadW(_target(service, account), _CRED_TYPE_GENERIC, 0, ctypes.byref(p)):
        return ""
    try:
        c = p.contents
        return bytes(c.CredentialBlob[:c.CredentialBlobSize]).decode("utf-16-le")
    finally:
        adv.CredFree(p)


def secret_exists(service, account=None):
    return bool(secret_get(service, account))


def secret_delete(service, account=None):
    _adv().CredDeleteW(_target(service, account), _CRED_TYPE_GENERIC, 0)
    return True


# ---------------------------------------------------------------- uygulamalar

def installed_apps():
    seen, apps = set(), []
    for root in START_MENUS:
        if not root.exists():
            continue
        for lnk in root.rglob("*.lnk"):
            n = lnk.stem
            low = n.lower()
            if low in seen or any(w in low for w in ("uninstall", "kaldır", "readme", "help", "yardım")):
                continue
            seen.add(low)
            apps.append({"name": n, "path": str(lnk), "uses": 0})
    return apps


def is_app(path):
    return str(path).lower().endswith((".lnk", ".exe")) and os.path.exists(path)


def app_installed(name):
    return any(a["name"].lower() == name.lower() or a["name"].lower().startswith(name.lower() + " ")
               for a in installed_apps())


def app_icon(path, out, size, helper=None):
    return False  # simge yerine arayuz bas harf rozetini gosterir


def user_full_name():
    """Windows hesabindaki gorunen ad (GetUserNameExW, NameDisplay=3)."""
    try:
        n = wintypes.DWORD(0)
        f = ctypes.windll.secur32.GetUserNameExW
        f(3, None, ctypes.byref(n))
        buf = ctypes.create_unicode_buffer(n.value)
        if f(3, buf, ctypes.byref(n)):
            return buf.value
    except Exception:
        pass
    return os.environ.get("USERNAME", "")


_KNOWN = {"Desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
          "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
          "Documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"}
_DIRS = None


def _known_folder(guid):
    """SHGetKnownFolderPath: OneDrive'a yonlendirilmis ya da baska diske tasinmis klasorlerin gercek yolu."""
    class GUID(ctypes.Structure):
        _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]
    g = GUID()
    ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p(guid), ctypes.byref(g))
    out = ctypes.c_wchar_p()
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) != 0:
        raise OSError("known folder")
    try:
        return Path(out.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(out)


def drives():
    """Bu bilgisayardaki diskler (sabit + cikarilabilir): [{path:'D:\\', label:'Veri (D:)', system:bool}]"""
    out = []
    try:
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        sysd = os.environ.get("SystemDrive", "C:").upper()
        for i in range(26):
            if not mask & (1 << i):
                continue
            root = f"{chr(65 + i)}:\\"
            if ctypes.windll.kernel32.GetDriveTypeW(root) not in (2, 3):  # 2 cikarilabilir, 3 sabit
                continue
            name = ctypes.create_unicode_buffer(261)
            ctypes.windll.kernel32.GetVolumeInformationW(root, name, 261, None, None, None, None, 0)
            out.append({"path": root, "label": f"{name.value or 'Yerel Disk'} ({root[:2]})", "system": root[:2].upper() == sysd})
    except Exception:
        pass
    return out


def pick_folder(title="Klasör seç"):
    """Windows'un klasor secme penceresi (en ustte acilir)."""
    t = title.replace("'", "''")
    ps = ("Add-Type -AssemblyName System.Windows.Forms; $f=New-Object System.Windows.Forms.Form -Property @{TopMost=$true};"
          f"$d=New-Object System.Windows.Forms.FolderBrowserDialog; $d.Description='{t}'; $d.ShowNewFolderButton=$true;"
          "if($d.ShowDialog($f) -eq 'OK'){[Console]::OutputEncoding=[Text.Encoding]::UTF8; $d.SelectedPath}")
    r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps], capture_output=True, timeout=600,
                       creationflags=0x08000000)
    p = r.stdout.decode("utf-8", "replace").strip()
    return p or None


def user_dirs():
    """Masaustu / Indirilenler / Belgeler'in gercek yerleri (orn. C:\\Users\\x\\OneDrive\\Masaüstü)."""
    global _DIRS
    if _DIRS is None:
        h, d = Path.home(), {}
        for k, guid in _KNOWN.items():
            try:
                d[k] = _known_folder(guid)
            except Exception:
                d[k] = h / k
        _DIRS = d
    return dict(_DIRS)


def backup_exclude(path):
    pass  # Windows Dosya Gecmisi icin kullaniciya ait bir haric tutma API'si yok
