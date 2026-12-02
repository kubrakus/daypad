"""Daypad — Windows'ta uygulama ikonunu avatara gore degistirir (macOS'taki Dock ikonunun karsiligi).

Arayuz avatari + vurgu rengini birkac boyutta PNG olarak cizer ve gonderir. Burada:
  1. PNG'lerden bir .ico dosyasi olusturulur (DATA_DIR/app-icon.ico),
  2. acik Daypad penceresinin ikonu degisir (baslik cubugu, gorev cubugu, Alt+Tab),
  3. Daypad'in KENDI kisayollari (Baslat menusu, masaustu, oturum acilisi, gorev cubuguna sabitlenen) bu ikonu gosterir.
Kisayollar yalnizca hedefi Daypad.exe olanlarsa degistirilir; baska hicbir dosyaya dokunulmaz. Daypad.exe'nin kendi ikonu
(kurulumdaki kurbaga) oldugu gibi kalir.
"""
import base64
import ctypes
import os
import struct
import sys
from ctypes import wintypes

ICON_NAME = "app-icon.ico"


def build_ico(pngs):
    """{boyut: png_bayt} -> .ico baytlari (PNG gomulu ICO; Windows Vista ve sonrasi)."""
    # boyut PNG'nin kendi basligindan okunur (IHDR); 256 ve ustu ICO'da 0 yazilir
    items = sorted((struct.unpack(">I", b[16:20])[0], b) for b in pngs.values() if b[:8] == b"\x89PNG\r\n\x1a\n" and len(b) > 24)
    if not items:
        raise ValueError("gecerli PNG yok")
    head = struct.pack("<HHH", 0, 1, len(items))
    offset = 6 + 16 * len(items)
    entries, blobs = b"", b""
    for size, data in items:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    return head + entries + blobs


def decode_pngs(urls):
    """{boyut: 'data:image/png;base64,...'} -> {boyut: png_bayt}"""
    out = {}
    for size, url in (urls or {}).items():
        if isinstance(url, str) and "base64," in url:
            out[int(size)] = base64.b64decode(url.split("base64,", 1)[1])
    return out


def save_icon(data_dir, pngs):
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, ICON_NAME)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(build_ico(pngs))
    os.replace(tmp, path)
    return path


# ---------------------------------------------------------------- pencere ikonu (Win32)

def _user32():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.LoadImageW.restype = wintypes.HANDLE
    u.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    u.SendMessageW.restype = wintypes.LPARAM
    u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u.EnumWindows.argtypes = [_ENUMPROC, wintypes.LPARAM]
    return u


_ENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM) if os.name == "nt" else None


def own_windows(title="Daypad"):
    """Bu surece ait, basligi `title` olan ust duzey pencereler."""
    u = _user32()
    pid, found = os.getpid(), []
    proto = _ENUMPROC

    def cb(hwnd, _):
        p = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid:
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(hwnd, buf, 256)
            if buf.value == title:
                found.append(hwnd)
        return True

    u.EnumWindows(proto(cb), 0)
    return found


def apply_to_window(hwnd, path):
    """WM_SETICON: buyuk (gorev cubugu, Alt+Tab) ve kucuk (baslik cubugu) ikon."""
    u = _user32()
    IMAGE_ICON, LR_LOADFROMFILE, WM_SETICON = 1, 0x10, 0x80
    big = u.LoadImageW(None, path, IMAGE_ICON, u.GetSystemMetrics(11), u.GetSystemMetrics(12), LR_LOADFROMFILE)   # SM_CXICON
    small = u.LoadImageW(None, path, IMAGE_ICON, u.GetSystemMetrics(49), u.GetSystemMetrics(50), LR_LOADFROMFILE)  # SM_CXSMICON
    if not big or not small:
        return False
    u.SendMessageW(hwnd, WM_SETICON, 1, big)
    u.SendMessageW(hwnd, WM_SETICON, 0, small)
    return True


# ---------------------------------------------------------------- kisayollar

def shortcut_dirs():
    appdata = os.environ.get("APPDATA", "")
    dirs = [
        os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs"),
        os.path.join(appdata, "Microsoft", "Internet Explorer", "Quick Launch", "User Pinned", "TaskBar"),
    ]
    try:
        import win32com.client
        dirs.append(win32com.client.Dispatch("WScript.Shell").SpecialFolders("Desktop"))
    except Exception:
        dirs.append(os.path.join(os.environ.get("USERPROFILE", ""), "Desktop"))
    return [d for d in dirs if d and os.path.isdir(d)]


def _norm(p):
    # realpath: kisa (8.3, ör. RUNNER~1) ve uzun yol bicimleri ayni sonuca iner
    return os.path.normcase(os.path.realpath(os.path.abspath(p)))


def _same(a, b):
    return bool(a) and bool(b) and _norm(a) == _norm(b)


def _icon_is(location, icon):
    path, _, idx = (location or "").rpartition(",")
    return bool(path) and idx.strip() == "0" and _same(path, icon)


def update_shortcuts(exe, icon, dirs=None):
    """Hedefi `exe` olan .lnk kisayollarinin ikonunu `icon` yapar. Degisen kisayol sayisini dondurur."""
    import win32com.client
    shell = win32com.client.Dispatch("WScript.Shell")
    n = 0
    for root in (dirs if dirs is not None else shortcut_dirs()):
        for dp, _dns, fns in os.walk(root):
            for fn in fns:
                if not fn.lower().endswith(".lnk"):
                    continue
                try:
                    sc = shell.CreateShortcut(os.path.join(dp, fn))
                    if _same(sc.TargetPath, exe) and not _icon_is(sc.IconLocation, icon):
                        sc.IconLocation = f"{icon},0"
                        sc.Save()
                        n += 1
                except Exception:
                    pass
    if n:
        try:
            ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED: Gezgin ikonlari yenilesin
        except Exception:
            pass
    return n


def set_app_icon(data_dir, urls, exe=None):
    """Arayuzden gelen avatar ikonunu her yere uygular."""
    path = save_icon(data_dir, decode_pngs(urls))
    for hwnd in own_windows():
        apply_to_window(hwnd, path)
    changed = 0
    if getattr(sys, "frozen", False):  # yalnizca kurulu uygulamada (gelistirme ortaminda python.exe'ye kisayol aranmaz)
        changed = update_shortcuts(exe or sys.executable, path)
    return {"ok": True, "shortcuts": changed}


def apply_saved(data_dir):
    """Acilista: daha once secilmis avatar ikonu varsa pencereye uygula."""
    path = os.path.join(data_dir, ICON_NAME)
    if os.path.exists(path):
        for hwnd in own_windows():
            apply_to_window(hwnd, path)
