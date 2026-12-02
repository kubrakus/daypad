#!/usr/bin/env python3
"""Daypad arayuz sunucusu — sadece 127.0.0.1, her istek token ile.

Dosyalar, Apple Notes, arama, duzenleme (plan/apply/undo) ve gercek bir zsh terminali (WebSocket + pty).
Hicbir uc dosya silmez.
"""
import base64
import hashlib
import json
import mimetypes
import os
import re
import secrets
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent))
import duzen as D  # noqa: E402
import launcher as L  # noqa: E402
import pim as PIM  # noqa: E402
import gmail as G  # noqa: E402
import mailclient as MC  # noqa: E402
import todos as TD  # noqa: E402
import maildb as X  # noqa: E402
import slacknotif as SN  # noqa: E402
import weekly as WK  # noqa: E402
import aitools as AT  # noqa: E402
import aiproviders as AP  # noqa: E402
import host as HOST  # noqa: E402  (H: istek isleyici sinifi)
import snippets as SNP  # noqa: E402
import organize as ORG  # noqa: E402
import agent as AG  # noqa: E402
import media as MED  # noqa: E402
import notestore as NS  # noqa: E402
import localai as LAI  # noqa: E402
import icscal as ICS  # noqa: E402  (Windows/Linux: takvim aboneligi)
import winmail as WM  # noqa: E402  (Windows: Outlook)  (Mac: Apple Notlar, diger: Daypad notlari)
NOTES_TRASH_LOG = D.DATA_DIR / "notes-trash.json"
SCRATCH = D.DATA_DIR / "scratch.json"  # karalama defteri (yerel, Apple Notes'a sadece onayla gider)

PORT = int(os.environ.get("DUZEN_PORT", "47821"))
UI_DIR = D.APP_DIR / "ui"
THUMBS = D.DATA_DIR / "thumbs"
TOKEN_FILE = D.DATA_DIR / "token"
HOME = str(Path.home())
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
ALLOWED_ORIGINS = {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}


def get_token():
    D.DATA_DIR.mkdir(parents=True, exist_ok=True)
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text().strip()
    t = secrets.token_urlsafe(24)
    TOKEN_FILE.write_text(t)
    os.chmod(TOKEN_FILE, 0o600)
    return t


TOKEN = get_token()


def code_version():
    """Diskteki kodun surumu (py dosyalarinin en yeni degisiklik zamani). Calisan surumle farkliysa arayuz uyarir."""
    try:
        return int(max(f.stat().st_mtime for f in Path(__file__).resolve().parent.glob("*.py")))
    except ValueError:
        return 0


RUNNING_VERSION = code_version()


def _under(rp, root):
    """rp, root'un kendisi ya da altinda mi? (Windows: buyuk/kucuk harf ve \\ ayiricisi)"""
    a, b = os.path.normcase(os.path.normpath(rp)), os.path.normcase(os.path.normpath(str(root)))
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


# ---- arayuz <-> sunucu yol bicimi: arayuz her yerde '/' gorur (Windows'ta C:/...), sunucu yerel bicimi kullanir
WIN = os.name == "nt"
_DRV = re.compile(r"^[A-Za-z]:[\\/]")


def _paths(o, out=True):
    if not WIN:
        return o
    if isinstance(o, os.PathLike):
        o = os.fspath(o)
    if isinstance(o, str):
        if len(o) < 4096 and "\n" not in o and _DRV.match(o):
            return o.replace("\\", "/") if out else o.replace("/", "\\")
        return o
    if isinstance(o, dict):
        return {_paths(k, out): _paths(v, out) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_paths(v, out) for v in o]
    return o


def _js(s):
    """HTML icindeki bir JS metnine guvenle yerlestir (Windows yollarindaki \\b, \\U kacis olmasin)."""
    return json.dumps(_paths(str(s)), ensure_ascii=False)[1:-1]


def allowed_roots():
    """Ev klasoru disinda izin verilen yerler: sistemin bildirdigi kullanici klasorleri, Daypad klasoru, secilen diskler."""
    return [os.path.realpath(str(d)) for d in list(D.user_dirs().values()) + [D.ROOT_DIR] + D.extra_roots()]


def in_vault(rp):
    m = VAULT["mount"]
    return bool(m) and _under(rp, m)


def safe_path(p):
    """Sadece ev dizini altindaki yollar (+ acik kasa); Library ve gizli sistem klasorleri disarida."""
    if not p:
        raise PermissionError("yol yok")
    rp = os.path.realpath(str(D.expand(p)))
    if in_vault(rp):
        if D.load_settings()["privacy"]["share_mode"]:
            raise PermissionError("paylasim modunda kasa kapali")
        touch_vault()
        return rp
    if rp.startswith("/Volumes/"):
        raise PermissionError("kasa kilitli")
    # ev dizini + isletim sisteminin bildirdigi Masaustu/Indirilenler/Belgeler (baska diske tasinmis olabilir)
    if any(_under(rp, d) for d in allowed_roots()):
        if _under(rp, os.path.join(HOME, "Library")):
            raise PermissionError("Library erisime kapali")
        return rp
    if not _under(rp, HOME):
        raise PermissionError("ev dizini disi")
    if _under(rp, os.path.join(HOME, "Library")) or _under(rp, os.path.join(HOME, "AppData")):
        raise PermissionError("Library erisime kapali")
    return rp


# ---------------------------------------------------------------- klasorler (Daypad klasoru, Duzenle kaynaklari, diskler)

def _root_lock():
    """Daypad klasoru degistirilebilir mi? Kasa eski klasordeyse hayir (kasa tasinmaz, silinmez)."""
    return "vault" if D.VAULT_IMG.exists() else ""


def folders_info():
    st = D.load_settings().get("folders") or {}
    cfg = D.load_rules()
    ud = D.user_dirs()
    try:
        used = any(x.name not in ("Notlar",) for x in os.scandir(D.ROOT_DIR))
    except OSError:
        used = False
    return {"root": str(D.ROOT_DIR), "root_default": str(D.DEFAULT_ROOT), "root_lock": _root_lock(), "root_used": used,
            "sources": [str(D.expand(s)) for s in cfg.get("sources", [])],
            "source_choices": [{"key": k, "path": str(v)} for k, v in ud.items()],
            "extra_roots": [str(x) for x in D.extra_roots()], "drives": HOST.drives(), "home": HOME, "win": os.name == "nt",
            "custom_rules": [{"kw": str(r.get("kw") or ""), "dest": str(r.get("dest") or "")} for r in st.get("custom_rules") or []]}


def folders_save(b):
    cur = D.load_settings().get("folders") or {}
    new = dict(cur)
    if "root" in b:
        r = str(b.get("root") or "").strip()
        if r and os.path.normcase(os.path.realpath(r)) != os.path.normcase(os.path.realpath(str(D.ROOT_DIR))):
            if _root_lock():
                raise PermissionError("Kasa şu anki Daypad klasöründe; klasör değiştirilemez")
            p = Path(os.path.abspath(r)) if os.path.isabs(r) else Path(r)
            if not p.is_absolute() or not p.parent.exists():
                raise ValueError("Geçerli bir klasör seç")
            if p.name.lower() not in ("daypad", "duzen") and p.exists() and any(p.iterdir()):
                p = p / "Daypad"  # dolu bir klasor secildiyse icine Daypad klasoru acilir (mevcut dosyalara dokunulmaz)
            p.mkdir(parents=True, exist_ok=True)
            new["root"] = str(p)
            D.set_root(p)
    if "sources" in b:
        srcs = []
        for s in b.get("sources") or []:
            p = D.expand(s)
            if p.is_dir() and str(p) not in srcs:
                srcs.append(D.tilde(str(p)) if D.tilde(str(p)).startswith("~") else str(p))
        new["sources"] = srcs
    if "extra_roots" in b:
        ex = []
        for s in b.get("extra_roots") or []:
            p = Path(str(s))
            if p.is_absolute() and p.is_dir() and str(p) not in ex:
                ex.append(str(p))
        new["extra_roots"] = ex
    if "custom_rules" in b:
        rules = []
        for r in (b.get("custom_rules") or [])[:50]:
            kw, dest = str(r.get("kw") or "").strip()[:60], str(r.get("dest") or "").strip()
            if len(kw) < 2:
                raise ValueError("Anahtar kelime en az 2 harf olmalı")
            if not dest or not os.path.isabs(dest):
                raise ValueError("Hedef klasör seç")
            dp = Path(dest)
            if not dp.is_dir():
                raise ValueError(f"Klasör bulunamadı: {dest}")
            if HOST.NAME == "win" and any(seg.lower() in ("windows", "program files", "program files (x86)", "appdata") for seg in dp.parts):
                raise PermissionError("Sistem klasörleri hedef olamaz")
            rules.append({"kw": kw, "dest": str(dp)})
        new["custom_rules"] = rules
    D.save_settings({"folders": new})
    _plan_cache["plan"] = None  # kurallar degisti: onizleme yeniden hesaplansin
    reindex_bg()
    return folders_info()


# ---------------------------------------------------------------- not araci (Daypad / Apple / klasor / Notion / OneNote)

def notes_config():
    c = NS.conf()
    out = {"provider": NS.kind(), "chosen": c.get("provider") or "", "apple": NS.APPLE, "win": os.name == "nt",
           "folder": c.get("folder") or "", "editor": c.get("editor") or "", "editors": NS.editors(),
           "daypad_dir": str(D.ROOT_DIR / "Notlar")}
    try:
        import notion as NO
        out["notion"] = {"connected": bool(NO.token()), "parent": c.get("notion_parent") or "", "parent_title": c.get("notion_parent_title") or ""}
    except Exception:
        out["notion"] = {"connected": False}
    if os.name == "nt":
        import onenote as ON
        out["onenote"] = {"available": ON.available(), "section": c.get("onenote_section") or "", "section_title": c.get("onenote_section_title") or ""}
    return out


def notes_config_save(b):
    cur = dict(NS.conf())
    pv = b.get("provider", cur.get("provider", ""))
    if pv and pv not in NS.PROVIDERS:
        raise ValueError("bilinmeyen not aracı")
    if pv == "apple" and not NS.APPLE:
        raise ValueError("Apple Notlar yalnızca Mac'te")
    if pv == "onenote" and os.name != "nt":
        raise ValueError("OneNote bağlantısı yalnızca Windows'ta")
    if "folder" in b:
        f = str(b.get("folder") or "")
        if f and not os.path.isdir(f):
            raise ValueError("klasör bulunamadı")
        cur["folder"] = f
    if pv == "folder" and not cur.get("folder"):
        raise ValueError("önce bir klasör seç")
    for k in ("editor", "notion_parent", "notion_parent_title", "onenote_section", "onenote_section_title", "notion_app"):
        if k in b:
            cur[k] = b[k]
    cur["provider"] = pv
    D.save_settings({"notes": cur})
    threading.Thread(target=lambda: notes_list(force=True), daemon=True).start()
    return notes_config()


# ---------------------------------------------------------------- kasa

VAULT = {"mount": None, "last": 0.0, "fails": 0}
_vault_lock = threading.Lock()


def refresh_vault():
    VAULT["mount"] = D.vault_mount()
    return VAULT["mount"]


def touch_vault():
    VAULT["last"] = time.time()


def vault_status():
    st = D.load_settings()["privacy"]
    m = VAULT["mount"]
    left = None
    if m:
        left = max(0, int(st["auto_lock_min"] * 60 - (time.time() - VAULT["last"])))
    return {"exists": D.vault().exists(), "unlocked": bool(m), "mount": m, "auto_lock_min": st["auto_lock_min"],
            "locks_in": left, "image": str(D.VAULT_IMG)}


def vault_create(pw):
    if D.vault().exists():
        raise ValueError("kasa zaten var")
    if len(pw) < 8:
        raise ValueError("sifre en az 8 karakter olmali")
    D.vault().create(pw)
    return vault_unlock(pw)


def vault_unlock(pw):
    with _vault_lock:
        if refresh_vault():
            touch_vault()
            return vault_status()
        if VAULT["fails"] >= 3:
            time.sleep(min(10, VAULT["fails"]))  # kaba kuvvete karsi yavaslat
        try:
            D.vault().unlock(pw)
        except PermissionError:
            VAULT["fails"] += 1
            time.sleep(1)
            raise
        VAULT["fails"] = 0
        refresh_vault()
        touch_vault()
        return vault_status()


def vault_lock(force=False):
    with _vault_lock:
        m = refresh_vault()
        if not m:
            return vault_status()
        D.vault().lock(force=force)  # acik dosya varsa RuntimeError
        VAULT["mount"] = D.vault_mount()
        return vault_status()


def auto_lock_loop():
    while True:
        time.sleep(20)
        try:
            if refresh_vault():
                st = D.load_settings()["privacy"]
                if st["share_mode"] or time.time() - VAULT["last"] > st["auto_lock_min"] * 60:
                    try:
                        vault_lock()
                    except RuntimeError:
                        vault_lock(force=True)
        except Exception:
            traceback.print_exc()


def vault_search(q, limit=20):
    m = VAULT["mount"]
    if not m or D.load_settings()["privacy"]["share_mode"]:
        return []
    toks = [t for t in D.re.split(r"[^\w]+", D.fold(q)) if t]
    out = []
    for dp, dns, fns in os.walk(m):
        dns[:] = [d for d in dns if not d.startswith(".")]
        for f in fns + dns:
            if f.startswith("."):
                continue
            fn = D.fold(D.nfc(f))
            if toks and all(t in fn for t in toks):
                p = os.path.join(dp, f)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                out.append({"path": p, "name": D.nfc(f), "is_dir": os.path.isdir(p), "size": st.st_size,
                            "mtime": st.st_mtime, "score": 30, "snippet": "", "private": True})
                if len(out) >= limit:
                    return out
    return out


# ---------------------------------------------------------------- onbellekli yardimcilar

_plan_cache = {"t": 0, "plan": None, "file": None, "busy": False}
_plan_lock = threading.Lock()


def fresh_plan():
    with _plan_lock:
        plan = D.build_plan()
        pj, _ = D.save_plan(plan)
        _plan_cache.update(t=time.time(), plan=plan, file=pj.name)
        return plan, pj.name


def cached_plan(max_age=600):
    if _plan_cache["plan"] is None or time.time() - _plan_cache["t"] > max_age:
        return fresh_plan()
    return _plan_cache["plan"], _plan_cache["file"]


_index_state = {"running": False, "last": None, "msg": ""}


def reindex_bg():
    if _index_state["running"]:
        return

    def run():
        _index_state["running"] = True
        try:
            import argparse
            import contextlib
            import io
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                D.cmd_index(argparse.Namespace(no_ocr=False, no_notes=False))
            _index_state["msg"] = buf.getvalue().strip().splitlines()[-1] if buf.getvalue().strip() else ""
        except Exception as e:  # noqa
            _index_state["msg"] = f"hata: {e}"
        finally:
            _index_state["running"] = False
            _index_state["last"] = time.time()
    threading.Thread(target=run, daemon=True).start()


_notes_cache = {"t": 0, "items": []}
def notes_list(force=False):
    if force or time.time() - _notes_cache["t"] > 20:
        d = NS.read_all()
        items = []
        for nid, name, md, pt in zip(d["ids"], d["names"], d["md"], d["pt"]):
            pt = pt or ""
            lines = [l for l in pt.split("\n") if l.strip()]
            items.append({"id": nid, "path": "notes:" + nid, "name": (name or (lines[0] if lines else "Adsiz not"))[:160],
                          "md": md, "preview": "\n".join(lines[1:6])[:400], "len": len(pt)})
        items.sort(key=lambda x: x["md"], reverse=True)
        _notes_cache.update(t=time.time(), items=items)
    return _notes_cache["items"]


_thumb_sem = threading.Semaphore(3)


def thumbnail_bytes(path, size):
    """Kasa icin: diske birakmadan uret, bayt olarak don."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        try:
            with _thumb_sem:
                subprocess.run(["qlmanage", "-t", "-s", str(size), "-o", td, path], capture_output=True, timeout=8)
        except (subprocess.TimeoutExpired, OSError):  # Windows/Linux'ta qlmanage yok: onizleme yerine rozet
            return None
        produced = list(Path(td).glob("*.png"))
        return produced[0].read_bytes() if produced else None


def thumbnail(path, size):
    st = os.stat(path)
    key = hashlib.sha1(f"{path}|{st.st_mtime}|{size}".encode()).hexdigest()
    THUMBS.mkdir(parents=True, exist_ok=True)
    out, none = THUMBS / f"{key}.png", THUMBS / f"{key}.none"
    if out.exists():
        return out
    if none.exists() or os.path.basename(path).startswith("~$"):
        return None  # daha once uretilemedi; tekrar deneme
    tmpdir = THUMBS / f"tmp-{key}"
    tmpdir.mkdir(exist_ok=True)
    try:
        with _thumb_sem:
            subprocess.run(["qlmanage", "-t", "-s", str(size), "-o", str(tmpdir), path],
                           capture_output=True, timeout=8)
        produced = list(tmpdir.glob("*.png"))
        if produced:
            produced[0].rename(out)
    except (subprocess.TimeoutExpired, OSError):  # qlmanage yalnizca macOS'ta
        pass
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    if not out.exists():
        none.touch()
        return None
    return out


def first_name():
    try:
        g = HOST.user_full_name()
        return (g.split()[0] if g else "").strip(",")
    except Exception:
        return ""


def dir_entries(path, limit=2000):
    out = []
    with os.scandir(path) as it:
        for e in it:
            if e.name.startswith(".") or e.name.startswith("~$"):
                continue
            try:
                st = e.stat()
            except OSError:
                continue
            is_dir = e.is_dir() and not e.name.endswith((".app", ".sparsebundle"))
            item = {"name": D.nfc(e.name), "path": e.path, "is_dir": is_dir, "mtime": st.st_mtime,
                    "size": 0 if is_dir else st.st_size,
                    "ext": "" if is_dir else os.path.splitext(e.name)[1].lstrip(".").lower()}
            if is_dir:
                try:
                    item["count"] = sum(1 for x in os.scandir(e.path) if not x.name.startswith("."))
                except OSError:
                    item["count"] = 0
            out.append(item)
            if len(out) >= limit:
                break
    return out


def tree_stats(root):
    files, size, recent = 0, 0, []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if not d.startswith(".")]
        for f in fns:
            if f.startswith(".") or f.startswith("~$"):
                continue
            p = os.path.join(dp, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            files += 1
            size += st.st_size
            recent.append((st.st_mtime, p))
    recent.sort(reverse=True)
    return files, size, [p for _, p in recent[:4]]




NOTIFY_Q = []          # Daypad.app'in cekip kendi adiyla gosterecegi bildirimler
LAST_APP_POLL = [0.0]


def push_notify(title, text, view="home"):
    title, text = D.tr(title), D.tr(text)
    """Daypad.app aciksa (son 3 dk icinde kuyrugu cekmisse) bildirimi uygulama gonderir; tiklayinca Daypad ilgili ekranda acilir.
    Uygulama yoksa macOS'un genel bildirimi (osascript) kullanilir."""
    if time.time() - LAST_APP_POLL[0] < 180:
        NOTIFY_Q.append({"id": uuid.uuid4().hex[:8], "title": title, "body": text, "view": view})
        del NOTIFY_Q[:-20]
        return
    HOST.notify(title, text)


ORG.NOTIFY_HOOK = push_notify
TD.NOTIFY_HOOK = push_notify


def organize_loop():
    """Desktop/Downloads'u izler: yeni bir sey gelince plani tazeler; ayara gore (gun sonu/esik) bildirim gonderir.
    HICBIR DOSYAYA DOKUNMAZ — tasima her zaman kullanicinin onayiyla."""
    time.sleep(45)
    last = None
    while True:
        try:
            snap = ORG.snapshot()
            if snap != last:
                fresh_plan()
                last = snap
            ORG.check(cached_plan(max_age=3600)[0], D.load_settings(), fire=True)
        except Exception:
            pass
        time.sleep(120)


def notes_loop():
    """Apple Notes icerigini 5 dakikada bir indekse tazele (salt okunur; notlara yazmaz)."""
    time.sleep(30)
    while True:
        try:
            if not _index_state.get("running"):
                c = D.db()
                D.notes_sync(c, int(time.time()))
                c.commit()
        except Exception:
            pass
        time.sleep(300)


def mark_private(items):
    """Kasaya gidecek (gizli kategori) dosyalari isaretle -> paylasim modunda UI bunlari orter."""
    cfg, st = D.load_rules(), D.load_settings()
    for it in items:
        p = it.get("path") or ""
        if p and not p.startswith("notes:") and not it.get("is_dir"):
            try:
                it["private"] = D.private_path(p, cfg, st)
            except Exception:
                pass
    return items


def overview():
    dz = D.ROOT_DIR
    cats = []
    if dz.exists():
        for e in sorted(os.scandir(dz), key=lambda x: x.name):
            if e.is_dir() and not e.name.startswith(".") and not e.name.endswith(".sparsebundle"):
                n, sz, rec = tree_stats(e.path)
                subs = sorted(x.name for x in os.scandir(e.path) if x.is_dir() and not x.name.startswith("."))
                cats.append({"name": e.name, "path": e.path, "files": n, "size": sz, "recent": rec, "subs": subs})
    plan, pfile = cached_plan()
    moves = [i for i in plan["items"] if i["kind"] == "move"]
    pending = {"count": len(moves), "size": sum(i["size"] for i in moves), "file": pfile, "created": plan["created"],
               "by_top": {}}
    pending["private"] = sum(1 for m in moves if m.get("private"))
    private_srcs = [m["src"] for m in moves if m.get("private")]
    for m in moves:
        t = m["category"].split("/")[0]
        pending["by_top"][t] = pending["by_top"].get(t, 0) + 1
    srcs = {}
    for s in ("Desktop", "Downloads"):
        p = D.expand("~/" + s)
        try:
            srcs[s] = sum(1 for x in os.scandir(p) if not x.name.startswith("."))
        except OSError:
            srcs[s] = None
    du = shutil.disk_usage("/")
    c = D.db()
    fv = D.favs(c, n_notes=0, n_files=10)
    refresh_vault()
    st = D.load_settings()
    return {"name": st["profile"]["name"] or first_name(), "settings": st, "vault": vault_status(), "cats": cats, "pending": pending, "sources": srcs,
            "disk": {"total": du.total, "free": du.free}, "pins": fv["pins"], "recent": fv["files"],
            "index": {**_index_state, "count": c.execute("SELECT count(*) FROM files").fetchone()[0]},
            "history": D.history()[:5], "private_srcs": private_srcs}


# ---------------------------------------------------------------- terminal oturumlari

class TermSession:
    def __init__(self, cwd):
        self.id = uuid.uuid4().hex[:12]
        self.buf = bytearray()
        self.ws = None
        self.lock = threading.Lock()
        self.alive = True
        env = dict(os.environ, TERM="xterm-256color", COLORTERM="truecolor", DUZEN_TERM="1")
        env.pop("DUZEN_PORT", None)
        self.pty = HOST.spawn_terminal(cwd, env)  # macOS/Linux: pty + kabuk, Windows: ConPTY + PowerShell
        self.pid = self.pty.pid
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        while True:
            try:
                data = self.pty.read(1.0)
            except OSError:
                break
            if data is None:  # zaman asimi
                if not self.alive:
                    break
                continue
            if not data:  # kabuk kapandi
                break
            with self.lock:
                self.buf += data
                if len(self.buf) > 300_000:
                    del self.buf[:len(self.buf) - 200_000]
                ws = self.ws
            if ws:
                try:
                    ws.send(data, binary=True)
                except OSError:
                    pass
        self.alive = False
        with self.lock:
            ws = self.ws
        if ws:
            try:
                ws.send(json.dumps({"t": "exit"}).encode(), binary=False)
                ws.close()
            except OSError:
                pass
        SESSIONS.pop(self.id, None)
        self.pty.reap()

    def write(self, s):
        self.pty.write(s.encode())

    def resize(self, cols, rows):
        self.pty.resize(cols, rows)

    def kill(self):
        self.pty.kill()


SESSIONS = {}


class WS:
    """Minimal RFC6455 sunucu tarafi (tek baglanti)."""

    def __init__(self, sock, rfile):
        self.sock, self.rfile = sock, rfile
        self.wlock = threading.Lock()

    def _recv_exact(self, n):
        b = self.rfile.read(n)
        if not b or len(b) < n:
            raise ConnectionError
        return b

    def recv(self):
        while True:
            h = self._recv_exact(2)
            op, ln, masked = h[0] & 0x0F, h[1] & 0x7F, h[1] & 0x80
            if ln == 126:
                ln = struct.unpack(">H", self._recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else b"\0\0\0\0"
            data = bytearray(self._recv_exact(ln)) if ln else bytearray()
            for i in range(len(data)):
                data[i] ^= mask[i % 4]
            if op == 8:
                raise ConnectionError
            if op == 9:
                self._send(10, bytes(data))
                continue
            if op in (1, 2, 0):
                return bytes(data)

    def _send(self, op, payload):
        n = len(payload)
        hdr = bytes([0x80 | op])
        if n < 126:
            hdr += bytes([n])
        elif n < 65536:
            hdr += bytes([126]) + struct.pack(">H", n)
        else:
            hdr += bytes([127]) + struct.pack(">Q", n)
        with self.wlock:
            self.sock.sendall(hdr + payload)

    def send(self, data, binary=True):
        self._send(2 if binary else 1, data)

    def close(self):
        try:
            self._send(8, b"")
        except OSError:
            pass


# ---------------------------------------------------------------- HTTP

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Daypad"

    def log_message(self, fmt, *args):
        pass

    # --- yardimcilar
    def _send(self, code, body=b"", ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(_paths(obj), ensure_ascii=False, default=str))

    def _file(self, path, ctype=None):
        ctype = ctype or mimetypes.guess_type(path)[0] or "application/octet-stream"
        size = os.path.getsize(path)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "private, max-age=60")
        self.send_header("X-Content-Type-Options", "nosniff")
        if ctype.startswith("text/html") or ctype == "image/svg+xml":
            # kullanici dosyasi HTML/SVG ise bu origin'de script calistirmasin
            self.send_header("Content-Security-Policy", "sandbox")
        self.end_headers()
        with open(path, "rb") as f:
            shutil.copyfileobj(f, self.wfile)

    def _guard(self, need_token=True):
        if self.headers.get("Host", "") not in ALLOWED_HOSTS:
            self._send(403, '{"error":"host"}')
            return False
        origin = self.headers.get("Origin")
        if origin and origin not in ALLOWED_ORIGINS:
            self._send(403, '{"error":"origin"}')
            return False
        if need_token:
            q = parse_qs(urlparse(self.path).query)
            tok = self.headers.get("X-Duzen-Token") or (q.get("token") or [""])[0]
            if not secrets.compare_digest(tok, TOKEN):
                self._send(401, '{"error":"token"}')
                return False
        return True

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return _paths(json.loads(self.rfile.read(n) or b"{}"), out=False) if n else {}

    # --- GET
    def do_GET(self):
        u = urlparse(self.path)
        q = _paths({k: v[0] for k, v in parse_qs(u.query).items()}, out=False)
        p = u.path
        try:
            if p.startswith("/r/"):  # React bolumleri (web/ kaynagindan derlenmis; gizli bilgi icermez)
                if not self._guard(need_token=False):
                    return
                f = (UI_DIR / "r" / os.path.basename(p)).resolve()
                return self._file(str(f), "text/javascript; charset=utf-8") if f.exists() and f.suffix == ".js" else self._send(404)
            if p.startswith("/i18n/"):  # dil sozlukleri (gizli bilgi icermez)
                if not self._guard(need_token=False):
                    return
                f = (UI_DIR / "i18n" / os.path.basename(p)).resolve()
                return self._file(str(f)) if f.exists() and f.suffix == ".json" else self._send(404)
            if p.startswith("/vendor/"):
                if not self._guard(need_token=False):
                    return
                f = (UI_DIR / "vendor" / os.path.basename(p)).resolve()
                return self._file(str(f)) if f.exists() else self._send(404)
            if p == "/api/ping":
                return self._json({"ok": True}) if self._guard() else None
            if p == "/" and "state" in q and ("code" in q or "error" in q):
                if not self._guard(need_token=False):
                    return
                try:
                    if q.get("error"):
                        raise RuntimeError(q["error"])
                    em = G.finish_auth(q["state"], q["code"])
                    msg, ok = f"Gmail bağlandı: {em}", True
                except Exception as e:  # noqa
                    msg, ok = f"Bağlanamadı: {e}", False
                page = ("<!doctype html><meta charset=utf-8><title>Daypad</title><body style=\"font:16px -apple-system,sans-serif;"
                        "display:grid;place-items:center;height:90vh;background:#f4f5f8\"><div style=\"text-align:center\">"
                        f"<div style=\"font-size:48px\">{'✅' if ok else '⚠️'}</div><h2>{msg}</h2>"
                        "<p>Bu sekmeyi kapatıp Daypad'e dönebilirsin.</p></div>")
                return self._send(200, page, "text/html; charset=utf-8")
            if not self._guard():
                return
            if p in ("/", "/index.html"):
                html = (UI_DIR / "app.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN).replace("__HOME__", _js(HOME)).replace("__ROOT__", _js(D.ROOT_DIR)).replace("__DATA__", _js(D.tilde(str(D.DATA_DIR)))).replace("__VAULT__", _js(D.tilde(str(D.VAULT_IMG)))).replace("__UDIRS__", _js(json.dumps(_paths({k: str(v) for k, v in D.user_dirs().items()}))))
                return self._send(200, html, "text/html; charset=utf-8",
                                  {"Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                                   "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                                   "connect-src 'self' ws://127.0.0.1:%d ws://localhost:%d; frame-src 'self'; "
                                   "media-src 'self'; object-src 'none'; base-uri 'none'" % (PORT, PORT)})
            if p == "/ws/term":
                return self._ws_term(q)
            if p == "/api/overview":
                return self._json(overview())
            if p == "/api/search":
                c = D.db()
                n = int(q.get("n", 30))
                allr = D.search(c, q.get("q", ""), 400)
                notes = [r for r in allr if r["path"].startswith("notes:")][:10]  # notlar dosyalarin arkasinda kaybolmasin
                files = [r for r in allr if not r["path"].startswith("notes:")][:n]
                res = vault_search(q.get("q", ""), 10) + mark_private(files) + notes
                return self._json(res)
            if p == "/api/settings":
                return self._json(D.load_settings())
            if p == "/api/folders":
                return self._json(folders_info())
            if p == "/api/notes/config":
                return self._json(notes_config())
            if p == "/api/notion/pages":
                import notion as NO
                return self._json({"pages": NO.pages(q.get("q", ""), limit=60)})
            if p == "/api/onenote/sections":
                import onenote as ON
                return self._json({"sections": ON.sections()})
            if p == "/api/localai":
                return self._json(LAI.status())
            if p == "/api/localai/progress":
                return self._json(LAI.progress())
            if p == "/api/avatar":
                f = D.DATA_DIR / "avatar.png"
                return self._file(str(f), "image/png") if f.exists() else self._send(404)
            if p == "/api/vault":
                refresh_vault()
                return self._json(vault_status())
            if p == "/api/launcher":
                d = L.load()
                out = {"items": d["items"], "stats": d["stats"], "engines": L.ENGINES, "ai": L.ai_status()}
                return self._json(out)
            if p == "/api/apps":
                return self._json(L.installed_apps())
            if p == "/api/appicon":
                f = L.app_icon(q.get("path", ""), int(q.get("s", 128)))
                return self._file(str(f), "image/png") if f else self._send(404)
            if p == "/api/favicon":
                f = L.favicon(q.get("url", ""))
                return self._file(str(f), "image/png") if f else self._send(404)
            if p == "/api/suggest/links":
                return self._json(L.suggest_links())
            if p == "/api/iterm/theme":
                return self._json(PIM.iterm_theme() or {})
            if p == "/api/calendar" and not D.addon_on("calendar"):
                return self._json({"events": [], "disabled": True})
            if p == "/api/calendar/ics":
                return self._json({"items": ICS.masked()})
            if p == "/api/calendar" and not HOST.CAPS["apple_calendar"]:
                return self._json(ICS.calendar(int(q.get("days", 7)), force=q.get("force") == "1"))
            if p == "/api/calendar":
                return self._json(PIM.calendar(int(q.get("days", 7)), force=q.get("force") == "1"))
            if p == "/api/scratch":
                try:
                    return self._json(json.loads(SCRATCH.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    return self._json({"pads": [{"id": "p1", "text": "", "t": 0}], "active": "p1"})
            if p == "/api/term/cwd":
                sess = SESSIONS.get(q.get("sid", ""))
                if not sess:
                    return self._json({"cwd": ""})
                cwd = sess.pty.cwd()
                return self._json({"cwd": cwd if cwd.startswith(str(Path.home())) else ""})
            if p == "/api/notes/trash":
                try:
                    log = json.loads(NOTES_TRASH_LOG.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    log = {}
                xs = NS.trash()
                for x in xs:
                    x["folder"] = (log.get(x["id"]) or {}).get("folder")
                    x["deleted_at"] = (log.get(x["id"]) or {}).get("t")
                return self._json(xs)
            if p == "/api/organize/suggest":
                return self._json(ORG.suggest(cached_plan()[0]))
            if p == "/api/notify/pull":  # Daypad.app dakikada bir ceker
                LAST_APP_POLL[0] = time.time()
                out = list(NOTIFY_Q)
                NOTIFY_Q.clear()
                return self._json({"items": out})
            if p == "/api/ai/providers":
                s = AP.status()
                s["claude_cli"] = bool(L.claude_bin())
                return self._json(s)
            if p == "/api/ai/models":
                try:
                    return self._json({"models": AP.list_models(q.get("p", ""), q.get("base") or None)})
                except AP.AIError as e:
                    return self._json({"error": str(e)}, 400)
            if p == "/api/caps":  # bu platformda hangi ozellikler var (arayuz olmayanlari gizler)
                return self._json({"platform": HOST.NAME, "caps": HOST.CAPS})
            if p == "/api/addons":
                mail_dir = D.HOME / "Library" / "Mail"
                return self._json({"addons": D.load_settings().get("addons", {}),
                                   "installed": {"slack": HOST.CAPS["slack"] and HOST.app_installed("Slack"),
                                                 "spotify": HOST.app_installed("Spotify"),
                                                 "music": HOST.CAPS["music"] and (HOST.app_installed("Spotify") or HOST.app_installed("Music") or HOST.NAME == "win"),
                                                 "mail": HOST.CAPS["mail"] and (not HOST.CAPS["apple_mail"] or (mail_dir.exists() and any(mail_dir.glob("V*")))),
                                                 "calendar": HOST.CAPS["calendar"]}})
            if p == "/api/media/now":
                if not D.addon_on("music"):
                    return self._json({"running": False, "disabled": True})
                return self._json(MED.now())
            if p == "/api/version":
                return self._json({"running": RUNNING_VERSION, "disk": code_version()})
            if p == "/api/organize/folders":
                root = D.ROOT_DIR
                out = []
                for dp, dns, _ in os.walk(root):
                    rel = os.path.relpath(dp, root)
                    dns[:] = sorted(d for d in dns if not d.startswith(".") and not d.endswith(".sparsebundle"))
                    if rel != "." and rel.count(os.sep) >= 2:
                        dns[:] = []
                    if rel != ".":
                        out.append(rel.replace(os.sep, "/"))
                return self._json({"root": str(root), "folders": out})
            if p == "/api/organize/content":  # yerel icerik eslestirme (OCR/metin; disari cikmaz)
                return self._json(ORG.content_suggest(cached_plan()[0]))
            if p == "/api/organize/status":
                return self._json(ORG.check(cached_plan()[0], D.load_settings(), fire=False))
            if p == "/api/weekly":
                return self._json(WK.collect())
            if p == "/api/snippets":
                return self._json(SNP.load())
            if p == "/api/snippets/harvest":
                d = NS.read_all()
                return self._json({"items": SNP.harvest(list(zip(d["names"], d["pt"])))})
            if p == "/api/slack":
                if not D.addon_on("slack"):
                    return self._json({"ok": False, "disabled": True, "items": []})
                st = SN.status()
                if not st.get("ok"):
                    return self._json({"ok": False, "reason": st.get("reason"), "items": []})
                me = [D.load_settings()["profile"].get("name", "")] + [e.split("@")[0] for a in X.accounts() for e in (a.get("emails") or [])]
                return self._json({"ok": True, "workspace": st.get("workspace"), "items": SN.recent(int(q.get("hours", 48)), me=me)})
            if p == "/api/mx/status":
                return self._json(X.status())
            if p == "/api/mx/labels":
                return self._json(X.labels())
            if p == "/api/mx/threads":
                return self._json(X.list_threads(q.get("label", "INBOX"), q.get("q", ""), q.get("page"), int(q.get("n", 30)),
                                                 unread_only=q.get("unread") == "1"))
            if p == "/api/mx/thread":
                return self._json(X.get_thread(q["id"], q.get("label", "INBOX"), mark_read=q.get("mark", "1") == "1"))
            if p == "/api/mx/contacts":
                return self._json(X.contacts(q.get("q", "")))
            if p == "/api/gmail/status":
                return self._json(G.status())
            if p == "/api/gmail/labels":
                return self._json(G.labels())
            if p == "/api/gmail/threads":
                return self._json(G.list_threads(q.get("label", "INBOX"), q.get("q", ""), q.get("page"), int(q.get("n", 30))))
            if p == "/api/gmail/thread":
                return self._json(G.get_thread(q["id"], mark_read=q.get("mark", "1") == "1"))
            if p == "/api/gmail/contacts":
                return self._json(G.contacts(q.get("q", "")))
            if p == "/api/mail/message":
                return self._json(PIM.mail_message(int(q.get("i", 0)), q.get("id", ""), mark=q.get("mark", "1") == "1"))
            if p.startswith("/api/mail") and not D.addon_on("mail"):
                return self._json({"state": "disabled", "messages": [], "unread": 0, "accounts": []})
            if p == "/api/mail" and HOST.NAME == "win":
                if not WM.available():
                    return self._json({"state": "mail_setup", "reason": "outlook", "messages": [], "unread": 0, "accounts": []})
                try:
                    return self._json(WM.inbox_brief(int(q.get("n", 15))))
                except Exception as e:  # noqa
                    return self._json({"state": "error", "error": str(e)[:160], "messages": [], "unread": 0})
            if p == "/api/mail":
                st = X.status()
                if not st["connected"]:
                    return self._json({"state": "mail_setup", "reason": st.get("reason"), "messages": [], "unread": 0, "accounts": []})
                try:
                    return self._json(X.inbox_brief(int(q.get("n", 15))))
                except Exception as e:  # noqa — ag/izin sorunu: ham hata degil kisa mesaj
                    return self._json({"state": "error", "error": str(e)[:160], "messages": [], "unread": 0})
            if p == "/api/todos":
                return self._json(TD.get())
            if p == "/api/ls":
                path = safe_path(q.get("path") or str(D.ROOT_DIR))
                if not os.path.isdir(path):
                    return self._json({"error": "klasor yok", "path": path}, 404)
                return self._json({"path": path, "entries": mark_private(dir_entries(path)), "pins": D.load_pins()})
            if p == "/api/thumb":
                path = safe_path(q.get("path"))
                if in_vault(path):
                    b = thumbnail_bytes(path, int(q.get("s", 320)))
                    return self._send(200, b, "image/png") if b else self._send(404)
                t = thumbnail(path, int(q.get("s", 320)))
                return self._file(str(t), "image/png") if t else self._send(404)
            if p == "/api/raw":
                path = safe_path(q.get("path"))
                return self._file(path)
            if p == "/api/text":
                path = safe_path(q.get("path"))
                with open(path, "rb") as f:
                    return self._json({"text": f.read(200_000).decode("utf-8", "replace")})
            if p == "/api/notes":
                return self._json(notes_list(force=q.get("force") == "1"))
            if p == "/api/note":
                return self._json(NS.body(q["id"]))
            if p == "/api/plan":
                plan, f = fresh_plan() if q.get("fresh") == "1" else cached_plan()
                return self._json({"file": f, **plan})
            if p == "/api/history":
                return self._json(D.history())
            if p == "/api/index":
                return self._json(_index_state)
            return self._send(404, '{"error":"yok"}')
        except PermissionError as e:
            return self._json({"error": str(e)}, 403)
        except G.NotConnected as e:
            return self._json({"error": str(e), "notConnected": True}, 409)
        except RuntimeError as e:
            return self._json({"error": str(e)}, 502)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as e:  # noqa
            traceback.print_exc()
            return self._json({"error": str(e)}, 500)

    # --- POST
    def do_POST(self):
        if not self._guard():
            return
        p = urlparse(self.path).path
        try:
            b = self._body()
            if p == "/api/open":
                path = b["path"]
                if path.startswith("notes:"):
                    NS.show(path[6:])
                else:
                    path = safe_path(path)
                    (HOST.reveal if b.get("reveal") else HOST.open_path)(path)
                D.record_open(path)
                return self._json({"ok": True})
            if p == "/api/note":
                text = (b.get("text") or "").strip()
                if not text:
                    return self._json({"error": "bos not"}, 400)
                nid = NS.add(text, markdown=bool(b.get("markdown")))
                notes_list(force=True)
                return self._json({"ok": True, "id": nid})
            if p == "/api/pin":
                pins = D.load_pins()
                path = b["path"] if b["path"].startswith("notes:") else safe_path(b["path"])
                if b.get("on", True) and path not in pins:
                    pins.append(path)
                elif not b.get("on", True) and path in pins:
                    pins.remove(path)
                D.save_pins(pins)
                return self._json({"pins": pins})
            if p == "/api/apply":
                pj = D.PLANS_DIR / os.path.basename(b["file"])
                plan = json.loads(pj.read_text(encoding="utf-8"))
                exclude = set(b.get("exclude") or [])
                moves = [i for i in plan["items"] if i["kind"] == "move" and i["src"] not in exclude]
                r = D.apply_moves(moves, log=lambda *_: None)
                if r.get("to_vault"):
                    shutil.rmtree(THUMBS, ignore_errors=True)  # kasaya giden dosyalarin onizlemeleri acikta kalmasin
                _plan_cache["plan"] = None
                reindex_bg()
                return self._json(r)
            if p == "/api/undo":
                r = D.undo_batch(b.get("batch"), log=lambda *_: None)
                _plan_cache["plan"] = None
                reindex_bg()
                return self._json(r)
            if p == "/api/index":
                reindex_bg()
                return self._json({"started": True})
            if p == "/api/folders":
                return self._json(folders_save(b))
            if p == "/api/notes/config":
                return self._json(notes_config_save(b))
            if p == "/api/notion/token":
                import notion as NO
                return self._json(NO.clear_token() if b.get("remove") else NO.set_token(b.get("token", "")))
            if p == "/api/localai/install":
                return self._json(LAI.install())
            if p == "/api/localai/start":
                return self._json(LAI.start())
            if p == "/api/localai/pull":
                return self._json(LAI.pull(str(b.get("model", ""))))
            if p == "/api/localai/omlx/install":
                return self._json(LAI.omlx_install())
            if p == "/api/localai/omlx/start":
                return self._json(LAI.omlx_start())
            if p == "/api/localai/omlx/pull":
                return self._json(LAI.omlx_pull(str(b.get("model", ""))))
            if p == "/api/localai/use":
                r = LAI.use(str(b.get("base_url", "")), str(b.get("model", "")))
                return self._json(r)
            if p == "/api/reset-settings":  # baştan başla: ayarlar silinmez, yanına yedek olarak taşınır
                bk = D.SETTINGS_FILE.with_name(f"settings.yedek-{time.strftime('%Y%m%d-%H%M%S')}.json")
                if D.SETTINGS_FILE.exists():
                    D.SETTINGS_FILE.rename(bk)
                return self._json({"ok": True, "backup": D.tilde(str(bk))})
            if p == "/api/pickfolder":
                got = HOST.pick_folder(str(b.get("title") or "Klasör seç")[:80])
                return self._json({"path": got})
            if p == "/api/settings":
                b = dict(b)
                b.pop("folders", None)  # klasor ayarlari yalnizca /api/folders uzerinden (dogrulamali)
                b.pop("notes", None)  # not araci yalnizca /api/notes/config uzerinden
                confirmed = b.pop("_confirm", False)
                tm = b["terminal"].get("mode") if isinstance(b.get("terminal"), dict) else None
                if tm == "iterm" and not confirmed:
                    b["terminal"] = {k: v for k, v in b["terminal"].items() if k != "mode"}  # iTerm'e gecis yalnizca onayla
                if tm and (tm != "iterm" or confirmed):
                    try:
                        with open(D.DATA_DIR / "settings-changes.log", "a", encoding="utf-8") as lf:
                            lf.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} terminal.mode={tm} ua={self.headers.get('User-Agent', '')[:60]}\n")
                    except OSError:
                        pass
                st = D.save_settings(b)
                if st["privacy"]["share_mode"] and refresh_vault():
                    try:
                        vault_lock()
                    except RuntimeError:
                        vault_lock(force=True)
                return self._json(st)
            if p == "/api/avatar":
                data = b.get("data", "")
                if "," in data:
                    data = data.split(",", 1)[1]
                raw = base64.b64decode(data)
                if len(raw) > 8_000_000:
                    return self._json({"error": "gorsel cok buyuk"}, 400)
                import tempfile
                with tempfile.NamedTemporaryFile(suffix=".img", delete=False) as tf:
                    tf.write(raw)
                out = D.DATA_DIR / "avatar.png"
                if sys.platform == "darwin":
                    r = subprocess.run(["sips", "-s", "format", "png", "-Z", "256", tf.name, "--out", str(out)], capture_output=True)
                    ok_img = r.returncode == 0
                else:  # sips yok: PNG/JPEG/WebP oldugu gibi saklanir, tarayici boyutlandirir
                    ok_img = raw[:8].startswith((b"\x89PNG", b"\xff\xd8\xff", b"RIFF"))
                    if ok_img:
                        out.write_bytes(raw)
                os.unlink(tf.name)
                if not ok_img:
                    return self._json({"error": "gorsel okunamadi"}, 400)
                D.save_settings({"profile": {"avatar": "image"}})
                return self._json({"ok": True})
            if p == "/api/launcher":
                d = L.save(b.get("items", []))
                out = {"items": d["items"], "stats": d["stats"], "engines": L.ENGINES, "ai": L.ai_status()}
                return self._json(out)
            if p == "/api/todos/add":
                return self._json(TD.add(b.get("text", ""), b.get("due"), b.get("source", "manual")))
            if p == "/api/todos/update":
                return self._json(TD.update(b["id"], **{k: b[k] for k in ("text", "due", "done") if k in b}))
            if p == "/api/todos/delete":
                TD.remove(b["id"])
                return self._json({"ok": True})
            if p == "/api/todos/meta":
                return self._json(TD.set_meta(**{k: b[k] for k in ("morning", "notify", "last_brief") if k in b}))
            if p == "/api/note/delete":
                nid = b.get("id", "")
                r = NS.delete(nid)
                if r.get("ok"):
                    try:
                        log = json.loads(NOTES_TRASH_LOG.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        log = {}
                    log[nid] = {"folder": r["folder"], "account": r["account"], "name": r["name"], "t": time.time()}
                    NOTES_TRASH_LOG.write_text(json.dumps(log, ensure_ascii=False), encoding="utf-8")
                    c = D.db()
                    for (fid,) in c.execute("SELECT id FROM files WHERE path=?", ("notes:" + nid,)).fetchall():
                        c.execute("DELETE FROM fts WHERE rowid=?", (fid,))
                        c.execute("DELETE FROM files WHERE id=?", (fid,))
                    c.commit()
                    notes_list(force=True)
                return self._json(r, 200 if r.get("ok") else 409)
            if p == "/api/note/restore":
                nid = b.get("id", "")
                try:
                    log = json.loads(NOTES_TRASH_LOG.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    log = {}
                ent = log.get(nid) or {}
                r = NS.restore(nid, b.get("account") or ent.get("account") or "iCloud", ent.get("folder") or "Notes")
                if r.get("ok"):
                    log.pop(nid, None)
                    NOTES_TRASH_LOG.write_text(json.dumps(log, ensure_ascii=False), encoding="utf-8")
                    c = D.db()
                    D.notes_sync(c, int(time.time()))
                    c.commit()
                    notes_list(force=True)
                return self._json(r, 200 if r.get("ok") else 409)
            if p == "/api/agent/plan":  # yalnizca PLAN: hicbir sey calistirmaz
                try:
                    return self._json(AG.plan(b.get("text", "")))
                except Exception as e:
                    return self._json({"error": str(e)[:300]}, 500)
            if p == "/api/agent/run":  # kullanici "Yap" dediginde
                return self._json(AG.run(b.get("actions") or []))
            if p == "/api/media/cmd" and not D.addon_on("music"):
                return self._json({"error": "Müzik eklentisi kapalı (Ayarlar › Eklentiler)"}, 400)
            if p == "/api/media/cmd":  # kullanicinin dogrudan tiklamasi (oynat/duraklat/sonraki/ara)
                try:
                    return self._json(MED.cmd(b.get("cmd", ""), b.get("q", "")))
                except Exception as e:
                    return self._json({"error": str(e)[:200]}, 400)
            if p == "/api/notify/test":
                push_notify("Daypad", "Bildirimler artık Daypad'den geliyor ✓ Tıklayınca Düzenle ekranı açılır.", "organize")
                return self._json({"ok": True, "via_app": time.time() - LAST_APP_POLL[0] < 180})
            if p == "/api/restart":  # yeni surume gec: kendini yeniden baslatir (terminal oturumlari kapanir)
                subprocess.Popen([sys.executable, str(Path(__file__).resolve().parent / "duzen.py"), "ui", "--restart", "--no-open"],
                                 stdin=subprocess.DEVNULL, stdout=open(D.DATA_DIR / "restart.log", "a"), stderr=subprocess.STDOUT, start_new_session=True, cwd=HOME)
                return self._json({"ok": True})
            if p == "/api/organize/keep":  # "yerinde birak, bir daha onerme" / geri al
                src = os.path.realpath(D.expand(b.get("src", "")))
                lst = set(D.load_list("organize-ignore.json"))
                (lst.add if b.get("on", True) else lst.discard)(src)
                D.save_list("organize-ignore.json", lst)
                _plan_cache["plan"] = None
                return self._json({"ok": True, "count": len(lst)})
            if p == "/api/organize/now":  # yeni gelen dosya icin 2 saat beklemeyi atla
                srcs = [os.path.realpath(D.expand(x)) for x in (b.get("srcs") or [b.get("src", "")]) if x]
                lst = {x for x in D.load_list("organize-now.json") if os.path.exists(x)} | set(srcs)
                D.save_list("organize-now.json", lst)
                _plan_cache["plan"] = None
                return self._json({"ok": True})
            if p == "/api/organize/accept":
                r = ORG.accept(b.get("items") or [])
                _plan_cache["plan"] = None
                return self._json(r)
            if p == "/api/privacy/sanitize":
                return self._json(D.sanitize_index(clear=bool(b.get("clear"))))
            if p == "/api/organize/ai-content":  # kullanici onayiyla: ad + kisa metin parcasi yapay zekaya
                try:
                    return self._json(ORG.ai_content_suggest(cached_plan()[0], srcs=b.get("srcs")))
                except Exception as e:
                    return self._json({"error": str(e)[:300]}, 500)
            if p == "/api/organize/ai":
                try:
                    return self._json(ORG.ai_suggest(cached_plan()[0]))
                except Exception as e:
                    return self._json({"error": str(e)[:300]}, 500)
            if p == "/api/translate":
                try:
                    return self._json(AT.translate(b.get("text", ""), b.get("to") or "auto", bool(b.get("polish"))))
                except Exception as e:
                    return self._json({"error": str(e)[:300]}, 500)
            if p == "/api/note/format":
                try:
                    text = b.get("text") or ""
                    if b.get("id") and not text:
                        text = NS.text(b["id"])["text"]
                    return self._json({"original": text, **AT.format_note(text)})
                except Exception as e:
                    return self._json({"error": str(e)[:300]}, 500)
            if p == "/api/snippets":
                return self._json(SNP.save(b.get("items") or []))
            if p == "/api/snippets/use":
                return self._json(SNP.bump(b.get("id", "")))
            if p == "/api/scratch":
                pads = [{"id": str(x.get("id", ""))[:20], "text": str(x.get("text", ""))[:200000], "t": x.get("t") or 0}
                        for x in (b.get("pads") or [])[:12]]
                if not pads:
                    return self._json({"error": "bos"}, 400)
                tmp = SCRATCH.with_suffix(".tmp")
                tmp.write_text(json.dumps({"pads": pads, "active": b.get("active") or pads[0]["id"]}, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, SCRATCH)  # yalnizca Duzen'in kendi karalama dosyasi
                return self._json({"ok": True, "t": time.time()})
            if p == "/api/slack/link":
                link = SN.web_to_deeplink(b.get("url", ""))
                if not link:
                    return self._json({"error": "Slack kanal bağlantısı tanınmadı (…slack.com/archives/C… olmalı)"}, 400)
                return self._json({"link": link})
            if p == "/api/mx/action":
                return self._json(X.thread_action(b["id"], b["act"], b.get("label", "INBOX")))
            if p == "/api/mx/send":
                return self._json(X.send(b, draft=bool(b.get("draft"))))
            if p == "/api/mx/upload":
                return self._json(MC.upload(b.get("name", "ek"), b.get("data", "")))
            if p == "/api/mx/attachment":
                name, data = X.attachment_file(b["msg"], b["att"])
                dl = D.expand("~/Downloads")
                base, ext = os.path.splitext(os.path.basename(b.get("name") or name))
                dst, n = dl / f"{base}{ext}", 1
                while dst.exists():  # asla ustune yazma
                    n += 1
                    dst = dl / f"{base} ({n}){ext}"
                dst.write_bytes(data)
                if b.get("open"):
                    HOST.open_path(dst)
                return self._json({"ok": True, "path": str(dst)})
            if p == "/api/gmail/client":
                G.save_client(b.get("json") or "")
                return self._json(G.status())
            if p == "/api/gmail/connect":
                url = G.auth_url(f"http://127.0.0.1:{PORT}/", b.get("hint"))
                HOST.open_url(url)
                return self._json({"ok": True, "url": url})
            if p == "/api/gmail/logout":
                G.logout()
                return self._json(G.status())
            if p == "/api/gmail/action":
                G.thread_action(b["id"], b["act"], b.get("label"))
                return self._json({"ok": True})
            if p == "/api/gmail/rsvp":
                return self._json(G.rsvp(str(b.get("id", "")), str(b.get("answer", ""))))
            if p == "/api/mx/rsvp":
                return self._json(X.rsvp(int(b.get("id", 0)), str(b.get("answer", ""))))
            if p == "/api/gmail/send":
                return self._json(G.send(b, draft=bool(b.get("draft"))))
            if p == "/api/gmail/upload":
                return self._json(MC.upload(b.get("name", "ek"), b.get("data", "")))
            if p == "/api/gmail/attachment":
                data = G.attachment_bytes(b["msg"], b["att"])
                dl = D.expand("~/Downloads")
                base, ext = os.path.splitext(os.path.basename(b.get("name") or "ek"))
                dst, n = dl / f"{base}{ext}", 1
                while dst.exists():  # asla ustune yazma
                    n += 1
                    dst = dl / f"{base} ({n}){ext}"
                dst.write_bytes(data)
                if b.get("open"):
                    HOST.open_path(dst)
                return self._json({"ok": True, "path": str(dst)})
            if p == "/api/launch":
                L.launch(b.get("item") or {}, b.get("q"))
                return self._json({"ok": True})
            if p == "/api/calendar/ics":  # takvim aboneligi ekle/kaldir (adres gizli saklanir)
                try:
                    return self._json({"items": ICS.add(b["add"]) if b.get("add") else ICS.remove(int(b.get("remove", -1)))})
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
            if p == "/api/mail/open":  # Windows: mesaji Outlook'ta ac
                return self._json(WM.open_message(b.get("id", "")))
            if p == "/api/ai/key":  # anahtar Anahtar Zinciri'ne gider, ayar dosyasina yazilmaz
                try:
                    if b.get("remove"):
                        AP.del_key(b.get("provider", ""))
                    else:
                        AP.set_key(b.get("provider", ""), b.get("key", ""))
                    return self._json({"ok": True, "has_key": AP.has_key(b.get("provider", ""))})
                except AP.AIError as e:
                    return self._json({"error": str(e)}, 400)
            if p == "/api/ai/test":
                try:
                    if (b.get("provider") or AP.provider()) == "claude-cli":
                        return self._json(L.claude_test())
                    return self._json(AP.test(b.get("provider") or None))
                except AP.AIError as e:
                    return self._json({"error": str(e)}, 400)
                except Exception as e:
                    return self._json({"error": f"Yapay zekâ hatası: {str(e)[:200]}"}, 400)
            if p == "/api/ai":
                return self._ai_stream(b)
            if p == "/api/sysopen":
                panes = {"accounts": "x-apple.systempreferences:com.apple.Internet-Accounts-Settings.extension",
                         "fda": "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles",
                         "calendar-privacy": "x-apple.systempreferences:com.apple.preference.security?Privacy_Calendars"}
                if HOST.NAME == "win":
                    panes = {"calendar-privacy": "ms-settings:privacy-calendar", "notifications": "ms-settings:notifications"}
                if b.get("pane") in panes:
                    HOST.open_settings(panes[b["pane"]])
                elif b.get("app") in ("Mail", "Calendar") and HOST.CAPS["apple_mail"]:
                    HOST.open_app(b["app"])
                elif b.get("message_id") and HOST.CAPS["apple_mail"]:
                    from urllib.parse import quote as _q
                    subprocess.run(["open", "message://%3c" + _q(b["message_id"].strip("<>"), safe="@.") + "%3e"])
                else:
                    return self._json({"error": "bilinmeyen"}, 400)
                return self._json({"ok": True})
            if p == "/api/iterm":
                cwd = b.get("cwd")
                if cwd:
                    cwd = safe_path(cwd)
                PIM.iterm(b.get("action", "open"), b.get("text", ""), cwd)
                return self._json({"ok": True})
            if p == "/api/vault/create":
                return self._json(vault_create(b.get("password", "")))
            if p == "/api/vault/unlock":
                if D.load_settings()["privacy"]["share_mode"]:
                    return self._json({"error": "Paylasim modu acikken kasa acilmaz"}, 403)
                return self._json(vault_unlock(b.get("password", "")))
            if p == "/api/vault/lock":
                return self._json(vault_lock(force=bool(b.get("force"))))
            if p == "/api/vault/ping":
                if refresh_vault():
                    touch_vault()
                return self._json(vault_status())
            if p == "/api/vault/chpass":
                old, new = b.get("old", ""), b.get("new", "")
                if len(new) < 8:
                    return self._json({"error": "yeni sifre en az 8 karakter olmali"}, 400)
                try:
                    D.vault().chpass(old, new)
                except PermissionError as e:
                    return self._json({"error": str(e)}, 403)
                return self._json({"ok": True})
            if p == "/api/term/kill":
                s = SESSIONS.get(b.get("sid"))
                if s:
                    s.kill()
                return self._json({"ok": True})
            return self._send(404, '{"error":"yok"}')
        except PermissionError as e:
            return self._json({"error": str(e)}, 403)
        except FileNotFoundError as e:
            return self._json({"error": str(e)}, 404)
        except G.NotConnected as e:
            return self._json({"error": str(e), "notConnected": True}, 409)
        except ValueError as e:
            return self._json({"error": str(e)}, 400)
        except RuntimeError as e:
            return self._json({"error": str(e)}, 409)
        except Exception as e:  # noqa
            traceback.print_exc()
            return self._json({"error": str(e)}, 500)

    # --- yapay zeka: parca parca (chunked, satir basina bir JSON)
    def _ai_stream(self, b):
        prompt = (b.get("prompt") or "").strip()
        if not prompt:
            return self._json({"error": "bos soru"}, 400)
        if not L.ai_status()["enabled"]:
            st = L.ai_status()
            return self._json({"error": f"Yapay zekâ kapalı ya da hazır değil ({st.get('name', '')}: {st.get('reason') or 'bulunamadı'})"}, 409)
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def write(obj):
            data = (json.dumps(obj, ensure_ascii=False) + "\n").encode()
            self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
            self.wfile.flush()
        try:
            fn = L.ai_stream
            fn(prompt, b.get("history") or [], write)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as e:  # noqa
            try:
                write({"t": "err", "x": str(e)[:300]})
                write({"t": "end"})
            except OSError:
                return
        try:
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except OSError:
            pass

    # --- terminal websocket
    def _ws_term(self, q):
        key = self.headers.get("Sec-WebSocket-Key")
        if not key or self.headers.get("Upgrade", "").lower() != "websocket":
            return self._send(400, '{"error":"ws"}')
        acc = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", acc)
        self.end_headers()
        self.wfile.flush()
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        ws = WS(self.connection, self.rfile)
        sess = SESSIONS.get(q.get("sid", ""))
        if not sess or not sess.alive:
            cwd = q.get("cwd") or HOME
            try:
                cwd = safe_path(cwd)
            except PermissionError:
                cwd = HOME
            sess = TermSession(cwd if os.path.isdir(cwd) else HOME)
            SESSIONS[sess.id] = sess
        ws.send(json.dumps({"t": "sid", "sid": sess.id}).encode(), binary=False)
        with sess.lock:
            old = sess.ws
            sess.ws = ws
            backlog = bytes(sess.buf)
        if old:
            old.close()
        if backlog:
            ws.send(backlog, binary=True)
        try:
            while True:
                msg = json.loads(ws.recv() or b"{}")
                if msg.get("t") == "i":
                    sess.write(msg.get("d", ""))
                elif msg.get("t") == "r":
                    sess.resize(int(msg["c"]), int(msg["r"]))
        except (ConnectionError, OSError, ValueError):
            pass
        finally:
            with sess.lock:
                if sess.ws is ws:
                    sess.ws = None
        self.close_connection = True


def harden_data_dir():
    """Veri klasoru yalnizca kullaniciya acik (700/600); turetilmis veriler (indeks, onizlemeler) Time Machine yedegine girmez."""
    os.umask(0o077)
    try:
        os.chmod(D.DATA_DIR, 0o700)
        for dp, dns, fns in os.walk(D.DATA_DIR):
            for d in dns:
                os.chmod(os.path.join(dp, d), 0o700)
            for f in fns:
                fp = os.path.join(dp, f)
                if not os.path.islink(fp):
                    os.chmod(fp, 0o600)
    except OSError:
        pass
    for target in [D.DATA_DIR / "index.db", D.DATA_DIR / "thumbs", D.DATA_DIR / "icons"] + list(D.DATA_DIR.glob("chrome-*.db")):
        HOST.backup_exclude(target)


def main():
    harden_data_dir()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    srv.daemon_threads = True
    print(f"Daypad: http://127.0.0.1:{PORT}/?token=***", flush=True)
    threading.Thread(target=cached_plan, daemon=True).start()
    refresh_vault()
    touch_vault()
    threading.Thread(target=auto_lock_loop, daemon=True).start()

    def morning_extra():
        try:
            import datetime as _dt
            cal = ((PIM.calendar(1) if HOST.CAPS["apple_calendar"] else ICS.calendar(1)) if D.addon_on("calendar") else {"events": []})
            today = _dt.date.today().isoformat()
            n = sum(1 for e in cal.get("events", []) if not e.get("allDay") and e.get("status") != "declined"
                    and _dt.datetime.fromisoformat(e["start"].replace("Z", "+00:00")).astimezone().date().isoformat() == today)
            parts = [f"{n} toplantın var"] if n else []
            return " · ".join(parts)
        except Exception:
            return ""
    threading.Thread(target=TD.morning_loop, args=(morning_extra,), daemon=True).start()

    def mail_keeper():
        """Mail motoru: kapaliysa gizli baslat; .emlx dizinini isit."""
        while True:
            try:
                if HOST.CAPS["apple_mail"] and D.addon_on("mail") and X.status().get("connected"):
                    X.ensure_mail()
                    X._emlx_map()
            except Exception:
                pass
            time.sleep(300)
    threading.Thread(target=mail_keeper, daemon=True).start()
    threading.Thread(target=notes_loop, daemon=True).start()
    threading.Thread(target=organize_loop, daemon=True).start()  # sadece kontrol eder; uygulama kullanici onayiyla
    try:
        srv.serve_forever()
    finally:
        for s in list(SESSIONS.values()):
            s.kill()


if __name__ == "__main__":
    main()
