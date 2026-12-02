"""Hizli erisim (uygulamalar, adresler, anahtar kelimeler), web aramasi ve yapay zeka koprusu.

- Ogeler ~/Library/Application Support/Daypad/launcher.json'da durur (kisisel; repo disinda).
- Site ikonlari Chrome'un YEREL favicon onbelleginden okunur; hicbir dis servise (or. Google favicon) istek atilmaz,
  boylece sirket ici alan adlari disari sizmaz.
- Yapay zeka: kurulu Claude Code CLI (`claude -p`) butun araclari kapali (--tools "") calistirilir;
  dosya okuyamaz, komut calistiramaz, sadece cevap verir.
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote, urlparse

import duzen as D
import host as H

LAUNCHER_FILE = D.DATA_DIR / "launcher.json"
ICONS = D.DATA_DIR / "icons"
APPICON = D.APP_DIR / "bin" / "appicon"
CHROME = Path.home() / "Library" / "Application Support" / "Google" / "Chrome" / "Default"

ENGINES = [
    {"id": "google", "name": "Google", "kw": "g", "tpl": "https://www.google.com/search?q={q}"},
    {"id": "ddg", "name": "DuckDuckGo", "kw": "d", "tpl": "https://duckduckgo.com/?q={q}"},
    {"id": "youtube", "name": "YouTube", "kw": "yt", "tpl": "https://www.youtube.com/results?search_query={q}"},
    {"id": "translate", "name": "Çevir → Türkçe", "kw": "cevir", "tpl": "https://translate.google.com/?sl=auto&tl=tr&text={q}"},
    {"id": "translate_en", "name": "Çevir → İngilizce", "kw": "ingce", "tpl": "https://translate.google.com/?sl=auto&tl=en&text={q}"},
    {"id": "maps", "name": "Haritalar", "kw": "harita", "tpl": "https://www.google.com/maps/search/{q}"},
    {"id": "github", "name": "GitHub", "kw": "gh", "tpl": "https://github.com/search?q={q}"},
    {"id": "claude_web", "name": "claude.ai", "kw": "cl", "tpl": "https://claude.ai/new?q={q}"},
    {"id": "chatgpt", "name": "ChatGPT", "kw": "gpt", "tpl": "https://chatgpt.com/?q={q}"},
]

_lock = threading.Lock()


# ---------------------------------------------------------------- uygulamalar

_apps_cache = {"t": 0, "apps": []}


def installed_apps():
    """Kurulu uygulamalar + Spotlight kullanim sayaci (cok kullanilan once)."""
    if time.time() - _apps_cache["t"] < 600 and _apps_cache["apps"]:
        return _apps_cache["apps"]
    # Daypad'in kendisi ve yardimcilari "sik kullandigin uygulamalar" listesinde cikmasin
    own = {"daypad", "duzen", "daypad takvim", "duzen takvim"}
    apps = [a for a in H.installed_apps() if a["name"].lower() not in own]
    apps.sort(key=lambda a: (-a["uses"], a["name"].lower()))
    _apps_cache.update(t=time.time(), apps=apps)
    return apps


def app_icon(path, size=128):
    if not H.is_app(path):
        return None
    ICONS.mkdir(parents=True, exist_ok=True)
    import hashlib
    out = ICONS / f"app-{hashlib.sha1(f'{path}|{size}|{os.stat(path).st_mtime}'.encode()).hexdigest()[:16]}.png"
    if not out.exists():
        H.app_icon(path, out, size, helper=APPICON)
    return out if out.exists() else None


# ---------------------------------------------------------------- site ikonlari (Chrome yerel onbellegi)

def _snapshot(name, max_age=3600):
    src = CHROME / name
    dst = D.DATA_DIR / f"chrome-{name.lower()}.db"
    if not src.exists():
        return None
    if not dst.exists() or time.time() - dst.stat().st_mtime > max_age:
        shutil.copy2(src, dst)  # Chrome dosyayi kilitledigi icin kopyadan okunur
    return dst


def favicon(url):
    host = urlparse(url).hostname
    if not host:
        return None
    ICONS.mkdir(parents=True, exist_ok=True)
    out = ICONS / f"fav-{host}.png"
    none = ICONS / f"fav-{host}.none"
    if out.exists():
        return out
    if none.exists() and time.time() - none.stat().st_mtime < 86400:
        return None
    db = _snapshot("Favicons")
    if db:
        try:
            c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            row = c.execute(
                "SELECT fb.image_data FROM icon_mapping im JOIN favicon_bitmaps fb ON fb.icon_id=im.icon_id "
                "WHERE im.page_url LIKE ? OR im.page_url LIKE ? ORDER BY fb.width DESC LIMIT 1",
                (f"https://{host}/%", f"http://{host}/%")).fetchone()
            if row and row[0]:
                out.write_bytes(row[0])
                return out
        except sqlite3.Error:
            pass
    none.touch()
    return None


NOISE = {"accounts.google.com", "www.google.com", "google.com", "localhost", "127.0.0.1", "consent.google.com",
         "www.youtube.com", "login.microsoftonline.com"}


def suggest_links(limit=40):
    """Chrome gecmisinden son 60 gunun en cok girilen alan adlari (sadece alan adi + baslik)."""
    db = _snapshot("History", max_age=600)
    if not db:
        return []
    existing = {urlparse(i.get("url", "")).hostname for i in load()["items"] if i.get("type") == "url"}
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    agg = {}
    for url, title, vc in c.execute(
            "SELECT url, title, visit_count FROM urls WHERE last_visit_time > "
            "(strftime('%s','now','-60 days')+11644473600)*1000000"):
        p = urlparse(url)
        h = p.hostname
        if not h or h in NOISE or p.scheme not in ("http", "https"):
            continue
        a = agg.setdefault(h, {"host": h, "url": f"{p.scheme}://{p.netloc}", "visits": 0, "title": "", "best": -1})
        a["visits"] += vc
        if vc > a["best"] and title:
            a["best"], a["title"] = vc, title[:60]
    out = sorted(agg.values(), key=lambda a: -a["visits"])
    return [dict(a, added=a["host"] in existing) for a in out[:limit]]


# ---------------------------------------------------------------- kayit

def _default():
    apps = [a for a in installed_apps() if a["uses"] > 0][:10]
    return {"items": [{"id": uuid.uuid4().hex[:8], "type": "app", "name": a["name"], "path": a["path"]} for a in apps],
            "stats": {}}


def load():
    with _lock:
        try:
            d = json.loads(LAUNCHER_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = _default()
            LAUNCHER_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        d.setdefault("stats", {})
        return d


def save(items):
    clean = []
    for it in items:
        t = it.get("type")
        if t == "app" and str(it.get("path", "")).endswith(".app"):
            clean.append({k: it[k] for k in ("id", "type", "name", "path", "kw") if k in it})
        elif t == "url" and urlparse(it.get("url", "")).scheme in ("http", "https", "slack"):
            clean.append({k: it[k] for k in ("id", "type", "name", "url", "kw", "tpl", "group", "src", "desc", "tags") if k in it})
        elif t == "cmd" and it.get("cmd"):
            clean.append({k: it[k] for k in ("id", "type", "name", "cmd", "kw", "group") if k in it})
    for it in clean:
        it.setdefault("id", uuid.uuid4().hex[:8])
    with _lock:
        try:
            d = json.loads(LAUNCHER_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {"stats": {}}
        d["items"] = clean
        LAUNCHER_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return load()


def bump(item_id):
    with _lock:
        d = json.loads(LAUNCHER_FILE.read_text(encoding="utf-8"))
        s = d.setdefault("stats", {}).setdefault(item_id, {"n": 0})
        s["n"] += 1
        s["last"] = time.time()
        LAUNCHER_FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def fill(tpl, q):
    return tpl.replace("{q}", quote(q, safe=""))


def open_url(url):
    if urlparse(url).scheme not in ("http", "https", "slack"):
        raise PermissionError("sadece http/https/slack adresleri acilir")
    H.open_url(url)


def launch(item, q=None):
    t = item.get("type")
    if t == "app":
        if not H.is_app(item.get("path", "")):
            raise PermissionError("gecersiz uygulama")
        H.open_app(item["path"])
    elif t == "url":
        open_url(fill(item["tpl"], q) if q and item.get("tpl") else item["url"])
    elif t == "engine":
        eng = next((e for e in ENGINES if e["id"] == item.get("id")), None)
        if not eng:
            raise ValueError("arama motoru yok")
        open_url(fill(eng["tpl"], q or ""))
    else:
        raise ValueError("bilinmeyen oge")
    if item.get("id") and t in ("app", "url"):
        bump(item["id"])


# ---------------------------------------------------------------- yapay zeka (Claude Code CLI, aracsiz)

def claude_bin():
    return shutil.which("claude") or next((p for p in ("/opt/homebrew/bin/claude", "/usr/local/bin/claude",
                                                       str(Path.home() / ".local/bin/claude")) if os.path.exists(p)), None)


def claude_diag():
    """Claude Code neden calismiyor? Hangi claude, hangi surum, giris bilgisi nerede, ortamda token var mi.
    Degerleri asla dondurmez; yalnizca var/yok ve yollar."""
    out = {"bin": claude_bin(), "all": [], "version": "", "env": [], "creds": "", "user": os.environ.get("USERNAME") or os.environ.get("USER", "")}
    try:
        if os.name == "nt":
            r = subprocess.run(["where", "claude"], capture_output=True, text=True, timeout=10, creationflags=0x08000000)
            out["all"] = [x.strip() for x in r.stdout.splitlines() if x.strip()]
        else:
            r = subprocess.run(["which", "-a", "claude"], capture_output=True, text=True, timeout=10)
            out["all"] = list(dict.fromkeys(x.strip() for x in r.stdout.splitlines() if x.strip()))
    except Exception:
        pass
    if out["bin"]:
        try:
            r = subprocess.run([out["bin"], "--version"], capture_output=True, text=True, timeout=20)
            out["version"] = (r.stdout or r.stderr).strip()[:60]
        except Exception as e:
            out["version"] = "calismadi: " + str(e)[:80]
    # bu degiskenler varsa Claude Code /login yerine onlari kullanir (suresi dolmussa /login ise yaramaz)
    out["env"] = [k for k in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CONFIG_DIR",
                              "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX") if os.environ.get(k)]
    cfg = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    cf = cfg / ".credentials.json"
    if cf.exists():
        out["creds"] = f"{cf} ({time.strftime('%d.%m %H:%M', time.localtime(cf.stat().st_mtime))})"
    elif sys.platform == "darwin":
        out["creds"] = "Anahtar Zinciri"
    return out


def claude_test():
    got, err = [], []
    ai_stream("Yalnızca 'tamam' yaz.", [], force_cli=True, write=lambda m: got.append(m.get("x", "")) if m.get("t") == "d" else err.append(m.get("x", "")) if m.get("t") == "err" else None)
    d = claude_diag()
    if err and not got:
        d["error"] = err[0]
    else:
        d["ok"], d["reply"] = True, "".join(got).strip()[:80]
    return d


def ai_status():
    import aiproviders as AP
    st = D.load_settings().get("ai", {})
    p = AP.provider()
    if p != "claude-cli":
        s = AP.status()
        return {"enabled": st.get("enabled", True) and s["ready"], "available": s["ready"], "provider": p,
                "name": s["name"], "model": s["model"], "local": s.get("local", False), "reason": s.get("reason", ""),
                "about": st.get("about", "")}
    b = claude_bin()
    return {"enabled": st.get("enabled", True) and bool(b), "available": bool(b), "provider": "claude-cli",
            "name": "Claude Code", "bin": b, "model": st.get("model", ""), "about": st.get("about", "")}


def ai_stream(prompt, history, write, force_cli=False):
    """Claude Code'u araclari kapali calistirir, metni parca parca write(dict) ile akitir."""
    st = D.load_settings()
    name, asst = st["profile"]["name"] or "kullanici", st["assistant"]["name"] or "Asistan"
    about = st.get("ai", {}).get("about", "")
    system = (f"Sen {asst}'sin; {name} adli kullanicinin bilgisayarindaki 'Daypad' uygulamasinda calisan kisisel asistansin. "
              f"{('Kullanici hakkinda: ' + about + ' ') if about else ''}"
              + ("Reply in English, friendly, short and clear. " if (st.get("lang") or "tr") != "tr" else "Turkce, samimi, kisa ve net cevap ver. ")
              + "Komut gerekiyorsa tek bir kod blogu ver. "
              "Dosyalara, internete veya kullanicinin sistemine erisimin yok; bilmedigin seyi uydurma, emin degilsen soyle.")
    convo = ""
    for m in (history or [])[-8:]:
        who = name if m.get("role") == "user" else asst
        convo += f"{who}: {m.get('text', '')[:2000]}\n"
    full = D.redact(f"Onceki konusma:\n{convo}\nYeni mesaj: {prompt}" if convo else prompt)
    import aiproviders as AP
    if AP.provider() != "claude-cli" and not force_cli:
        return AP.stream(system, full, write)
    b = claude_bin()
    if not b:
        write({"t": "err", "x": "Claude Code (claude komutu) bulunamadi."})
        return
    args = [b, "-p", "--tools", "", "--no-session-persistence", "--strict-mcp-config",
            "--output-format", "stream-json", "--include-partial-messages", "--verbose", "--system-prompt", system]
    model = st.get("ai", {}).get("model")
    if model:
        args += ["--model", model]
    args.append(full)
    cwd = D.DATA_DIR / "ai-cwd"
    cwd.mkdir(parents=True, exist_ok=True)
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", cwd=str(cwd))  # Windows: yerel kod sayfasi Turkce harfleri bozuyordu
    streamed = False
    deadline = time.time() + 180
    try:
        for line in p.stdout:
            if time.time() > deadline:
                p.kill()
                write({"t": "err", "x": "zaman asimi"})
                return
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "stream_event":
                e = ev.get("event", {})
                if e.get("type") == "content_block_delta" and e.get("delta", {}).get("type") == "text_delta":
                    streamed = True
                    write({"t": "d", "x": e["delta"]["text"]})
            elif ev.get("type") == "result":
                if ev.get("is_error"):
                    write({"t": "err", "x": str(ev.get("result") or "hata")[:300]})
                elif not streamed and ev.get("result"):
                    write({"t": "d", "x": ev["result"]})
        p.wait(timeout=10)
        if p.returncode not in (0, None) and not streamed:
            write({"t": "err", "x": (p.stderr.read() or "claude hata verdi")[:300]})
    finally:
        if p.poll() is None:
            p.kill()
    write({"t": "end"})
