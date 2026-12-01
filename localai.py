"""Yerel yapay zeka — Ollama / LM Studio / MLX sunuculari. Yazdiklarin bu bilgisayardan cikmaz.

  status()            -> hangi yerel servisler calisiyor, Ollama kurulu mu, hangi modeller var, bellek, oneri
  install()           -> Ollama'yi resmi yoldan kurar (Windows: winget, Mac: Homebrew; yoksa resmi indirme sayfasi)
  start()             -> kurulu ama calismayan Ollama'yi baslatir
  pull(model)         -> modeli arka planda indirir; ilerleme progress() ile okunur
  use(base_url, model)-> Daypad'in asistanini bu yerel modele baglar (ai.provider = compat)

Kurallar: hicbir sey sormadan kurulmaz (arayuz once onay alir); model silinmez; ek Python paketi yok.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import duzen as D

OLLAMA = "http://127.0.0.1:11434"
SERVERS = [  # OpenAI uyumlu yerel servisler (adres, ad)
    ("http://127.0.0.1:11434/v1", "Ollama"),
    ("http://127.0.0.1:1234/v1", "LM Studio"),
    ("http://127.0.0.1:8080/v1", "MLX sunucusu"),
    ("http://127.0.0.1:10240/v1", "MLX sunucusu"),
]
# Bellege gore oneriler (Ollama kutuphanesindeki adlar). Turkce'de iyi sonuc veren, lisansi acik modeller.
MODELS = [
    {"id": "gemma3:4b", "name": "Gemma 3 · 4B", "size_gb": 3.3, "min_ram": 8, "note": "hızlı, çoğu bilgisayarda çalışır"},
    {"id": "qwen2.5:7b", "name": "Qwen 2.5 · 7B", "size_gb": 4.7, "min_ram": 16, "note": "dengeli; özet ve çeviride iyi"},
    {"id": "gemma3:12b", "name": "Gemma 3 · 12B", "size_gb": 8.1, "min_ram": 24, "note": "daha isabetli, daha yavaş"},
    {"id": "llama3.2:3b", "name": "Llama 3.2 · 3B", "size_gb": 2.0, "min_ram": 6, "note": "en hafif"},
]
_PULL = {"model": "", "status": "", "done": 0, "total": 0, "error": "", "running": False, "t": 0}
_LOCK = threading.Lock()


def _get(url, timeout=1.5):
    with urllib.request.urlopen(urllib.request.Request(url), timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def ram_gb():
    try:
        if sys.platform == "darwin":
            return round(int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout) / 2**30)
        if os.name == "nt":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                            ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong), ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong),
                            ("ae", ctypes.c_ulonglong)]
            m = MS()
            m.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return round(m.total / 2**30)
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30)
    except Exception:
        return 0


def ollama_bin():
    cands = [shutil.which("ollama")]
    if os.name == "nt":
        cands.append(str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"))
    else:
        cands += ["/opt/homebrew/bin/ollama", "/usr/local/bin/ollama", "/Applications/Ollama.app/Contents/Resources/ollama"]
    return next((c for c in cands if c and os.path.exists(c)), None)


def status():
    running = []
    for url, name in SERVERS:
        try:
            ms = _get(url + "/models").get("data") or []
            running.append({"name": name, "base_url": url, "models": [m.get("id") for m in ms if m.get("id")]})
        except Exception:
            continue
    ram = ram_gb()
    rec = next((m["id"] for m in sorted(MODELS, key=lambda m: -m["min_ram"]) if ram >= m["min_ram"] and m["id"] != "llama3.2:3b"), "llama3.2:3b")
    ai = D.load_settings().get("ai", {})
    cur = ((ai.get("providers") or {}).get("compat") or {}) if ai.get("provider") == "compat" else {}
    return {"running": running, "ollama_installed": bool(ollama_bin()), "ollama_running": any(r["name"] == "Ollama" for r in running),
            "ram_gb": ram, "models": MODELS, "recommended": rec, "can_install": _installer() is not None,
            "installer": (_installer() or [""])[0], "current": cur, "pull": progress(),
            "download_url": "https://ollama.com/download"}


def _installer():
    if os.name == "nt" and shutil.which("winget"):
        return ["winget", "install", "--id", "Ollama.Ollama", "-e", "--silent", "--accept-source-agreements", "--accept-package-agreements"]
    if sys.platform == "darwin":
        brew = shutil.which("brew") or next((b for b in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew") if os.path.exists(b)), None)
        if brew:
            return [brew, "install", "ollama"]
    return None


def install():
    """Resmi kanaldan kurar. Kurulum araci yoksa indirme sayfasini acar (kullanici kendisi kurar)."""
    cmd = _installer()
    if not cmd:
        import host
        host.open_url("https://ollama.com/download")
        return {"ok": True, "opened": "https://ollama.com/download"}
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, **kw)
    if r.returncode != 0 and not ollama_bin():
        return {"ok": False, "error": (r.stderr or r.stdout or "kurulum başarısız")[-400:]}
    start()
    return {"ok": True, "installed": bool(ollama_bin())}


def start():
    """Kurulu Ollama calismiyorsa arka planda baslatir (servis kendi sureci olarak kalir)."""
    try:
        _get(OLLAMA + "/api/version")
        return {"ok": True, "already": True}
    except Exception:
        pass
    b = ollama_bin()
    if not b:
        return {"ok": False, "error": "Ollama kurulu değil"}
    kw = {"creationflags": 0x08000000 | 0x00000008} if os.name == "nt" else {"start_new_session": True}
    subprocess.Popen([b, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, **kw)
    for _ in range(40):
        time.sleep(0.25)
        try:
            _get(OLLAMA + "/api/version")
            return {"ok": True}
        except Exception:
            continue
    return {"ok": False, "error": "Ollama başlatılamadı"}


def progress():
    with _LOCK:
        return dict(_PULL)


def _pull_worker(model):
    try:
        req = urllib.request.Request(OLLAMA + "/api/pull", data=json.dumps({"model": model, "stream": True}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            for line in r:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                with _LOCK:
                    if ev.get("error"):
                        _PULL["error"] = str(ev["error"])[:300]
                    _PULL["status"] = ev.get("status", _PULL["status"])
                    if ev.get("total"):
                        _PULL["total"], _PULL["done"] = ev["total"], ev.get("completed", 0)
                    _PULL["t"] = time.time()
    except Exception as e:
        with _LOCK:
            _PULL["error"] = str(e)[:300]
    finally:
        with _LOCK:
            _PULL["running"] = False
            if not _PULL["error"]:
                _PULL["status"] = "success"


def pull(model):
    if not model or any(c in model for c in " /\\;&|"):
        raise ValueError("geçersiz model adı")
    if not start().get("ok"):
        raise RuntimeError("Ollama çalışmıyor")
    with _LOCK:
        if _PULL["running"]:
            return dict(_PULL)
        _PULL.update({"model": model, "status": "başlıyor", "done": 0, "total": 0, "error": "", "running": True, "t": time.time()})
    threading.Thread(target=_pull_worker, args=(model,), daemon=True).start()
    return progress()


def use(base_url, model):
    if not base_url.startswith(("http://127.0.0.1", "http://localhost")):
        raise ValueError("yalnızca bu bilgisayardaki servisler")
    D.save_settings({"ai": {"enabled": True, "provider": "compat", "providers": {"compat": {"base_url": base_url, "model": model}}}})
    return {"ok": True}
