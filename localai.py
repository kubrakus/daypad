"""Yerel yapay zeka — Ollama / oMLX / LM Studio / MLX sunuculari. Yazdiklarin bu bilgisayardan cikmaz.

  status()            -> hangi yerel servisler calisiyor, Ollama kurulu mu, hangi modeller var, bellek, oneri
  install()           -> Ollama'yi resmi yoldan kurar (Windows: winget, Mac: Homebrew; yoksa resmi indirme sayfasi)
  start()             -> kurulu ama calismayan Ollama'yi baslatir
  pull(model)         -> modeli arka planda indirir; ilerleme progress() ile okunur
  use(base_url, model)-> Daypad'in asistanini bu yerel modele baglar (ai.provider = compat)
  omlx_*              -> Apple Silicon Mac'te oMLX (Apple MLX motoru): kur, baslat, MLX modeli indir

Kurallar: hicbir sey sormadan kurulmaz (arayuz once onay alir); model silinmez; ek Python paketi yok.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import duzen as D

OLLAMA = "http://127.0.0.1:11434"
SERVERS = [  # OpenAI uyumlu yerel servisler (adres, ad)
    ("http://127.0.0.1:11434/v1", "Ollama"),
    ("http://127.0.0.1:8000/v1", "oMLX"),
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
# oMLX icin Hugging Face'teki MLX bicimli karsiliklari (mlx-community, 4-bit). Boyutlar gercek dosya toplamlari.
MLX_MODELS = [
    {"id": "mlx-community/gemma-3-4b-it-4bit", "name": "Gemma 3 · 4B", "size_gb": 3.4, "min_ram": 8, "note": "hızlı, çoğu Mac'te çalışır"},
    {"id": "mlx-community/Qwen2.5-7B-Instruct-4bit", "name": "Qwen 2.5 · 7B", "size_gb": 4.3, "min_ram": 16, "note": "dengeli; özet ve çeviride iyi"},
    {"id": "mlx-community/gemma-3-12b-it-4bit", "name": "Gemma 3 · 12B", "size_gb": 8.1, "min_ram": 24, "note": "daha isabetli, daha yavaş"},
    {"id": "mlx-community/Llama-3.2-3B-Instruct-4bit", "name": "Llama 3.2 · 3B", "size_gb": 1.8, "min_ram": 6, "note": "en hafif"},
]
OMLX_RELEASES = "https://github.com/jundot/omlx/releases"
_PULL = {"model": "", "engine": "", "status": "", "done": 0, "total": 0, "error": "", "running": False, "t": 0}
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
    running, seen = [], set()
    servers = list(SERVERS)
    op = omlx_port()
    if op != 8000:
        servers.insert(1, (f"http://127.0.0.1:{op}/v1", "oMLX"))
    for url, name in servers:
        if url in seen:
            continue
        seen.add(url)
        try:
            ms = _get(url + "/models").get("data") or []
            running.append({"name": name, "base_url": url, "models": [m.get("id") for m in ms if m.get("id")]})
        except urllib.error.HTTPError as e:  # calisiyor ama anahtar istiyor
            if e.code in (401, 403):
                running.append({"name": name, "base_url": url, "models": [], "auth": True})
        except Exception:
            continue
    ram = ram_gb()
    rec = next((m["id"] for m in sorted(MODELS, key=lambda m: -m["min_ram"]) if ram >= m["min_ram"] and m["id"] != "llama3.2:3b"), "llama3.2:3b")
    mrec = next((m["id"] for m in sorted(MLX_MODELS, key=lambda m: -m["min_ram"]) if ram >= m["min_ram"] and m["min_ram"] > 6), MLX_MODELS[-1]["id"])
    ai = D.load_settings().get("ai", {})
    cur = ((ai.get("providers") or {}).get("compat") or {}) if ai.get("provider") == "compat" else {}
    return {"running": running, "ollama_installed": bool(ollama_bin()), "ollama_running": any(r["name"] == "Ollama" for r in running),
            "ram_gb": ram, "models": MODELS, "recommended": rec, "can_install": _installer() is not None,
            "installer": (_installer() or [""])[0], "current": cur, "pull": progress(),
            "download_url": "https://ollama.com/download",
            "omlx": {"supported": omlx_supported(), "installed": bool(omlx_bin() or OMLX_APP.exists()), "port": op,
                     "can_install": bool(_brew()), "models": MLX_MODELS, "recommended": mrec,
                     "local": [m["id"] for m in MLX_MODELS if (omlx_model_dir() / _mname(m["id"])).is_dir()]}}


def _installer():
    if os.name == "nt" and shutil.which("winget"):
        return ["winget", "install", "--id", "Ollama.Ollama", "-e", "--silent", "--accept-source-agreements", "--accept-package-agreements"]
    if sys.platform == "darwin" and _brew():
        return [_brew(), "install", "ollama"]
    return None


def _brew():
    if sys.platform != "darwin":
        return None
    return shutil.which("brew") or next((b for b in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew") if os.path.exists(b)), None)


def install():
    """Resmi kanaldan kurar. Kurulum araci yoksa indirme sayfasini acar (kullanici kendisi kurar)."""
    cmd = _installer()
    if not cmd:
        import host
        host.open_url("https://ollama.com/download")
        return {"ok": True, "opened": "https://ollama.com/download"}
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=1800, **kw)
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
    with _LOCK:
        _PULL["engine"] = "ollama"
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


# ---- oMLX (yalnizca Apple Silicon Mac, macOS 15+) — https://github.com/jundot/omlx, Apache 2.0
# Kurulum: Homebrew (resmi tap) ya da resmi .dmg. Sunucu varsayilan olarak 127.0.0.1:8000, modeller ~/.omlx/models.
# Modeller Hugging Face'ten Daypad tarafindan indirilir (ek paket yok); oMLX klasordeki alt dizinleri model olarak gorur.

OMLX_APP = Path("/Applications/oMLX.app")


def omlx_supported():
    if sys.platform != "darwin" or os.uname().machine != "arm64":
        return False
    try:
        import platform
        return int(platform.mac_ver()[0].split(".")[0]) >= 15
    except (ValueError, IndexError):
        return False


def omlx_bin():
    cands = [shutil.which("omlx"), str(Path.home() / ".omlx" / "bin" / "omlx"), "/opt/homebrew/bin/omlx", "/usr/local/bin/omlx"]
    return next((c for c in cands if c and os.path.exists(c)), None)


def _omlx_base():
    try:  # uygulama veri klasorunu tasidiysa yolu bu dosyada tutar
        b = (Path.home() / "Library" / "Application Support" / "oMLX" / "base-path").read_text(encoding="utf-8").strip()
        if b:
            return Path(b).expanduser()
    except OSError:
        pass
    return Path.home() / ".omlx"


def _omlx_settings():
    try:
        return json.loads((_omlx_base() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def omlx_port():
    try:
        return int((_omlx_settings().get("server") or {}).get("port") or 8000)
    except (TypeError, ValueError):
        return 8000


def omlx_model_dir():
    m = _omlx_settings().get("model") or {}
    dirs = m.get("model_dirs") or ([m["model_dir"]] if m.get("model_dir") else [])
    return Path(dirs[0]).expanduser() if dirs else _omlx_base() / "models"


def _omlx_url():
    return f"http://127.0.0.1:{omlx_port()}"


def _mname(repo):
    return repo.rsplit("/", 1)[-1]


def omlx_install():
    """Homebrew varsa resmi tap'ten kurar; yoksa resmi surum sayfasini acar (.dmg'yi kullanici kurar)."""
    if not omlx_supported():
        return {"ok": False, "error": "oMLX yalnızca Apple Silicon Mac'te, macOS 15 ve sonrasında çalışır"}
    brew = _brew()
    if not brew:
        import host
        host.open_url(OMLX_RELEASES)
        return {"ok": True, "opened": OMLX_RELEASES}
    for cmd in ([brew, "tap", "jundot/omlx", "https://github.com/jundot/omlx"], [brew, "install", "jundot/omlx/omlx"]):
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=1800)
        if r.returncode != 0 and not omlx_bin():
            return {"ok": False, "error": (r.stderr or r.stdout or "kurulum başarısız")[-400:]}
    omlx_start()
    return {"ok": True, "installed": bool(omlx_bin())}


def _omlx_up():
    try:
        _get(_omlx_url() + "/v1/models")
        return True
    except urllib.error.HTTPError as e:
        return e.code in (401, 403)
    except Exception:
        return False


def omlx_start(restart=False):
    if _omlx_up() and not restart:
        return {"ok": True, "already": True}
    b = omlx_bin()
    if b:
        subprocess.run([b, "restart" if restart else "start"], capture_output=True, text=True, timeout=120)
    elif OMLX_APP.exists():
        subprocess.run(["open", "-g", "-a", str(OMLX_APP)], capture_output=True)
    else:
        return {"ok": False, "error": "oMLX kurulu değil"}
    for _ in range(120):
        time.sleep(0.5)
        if _omlx_up():
            return {"ok": True}
    return {"ok": False, "error": "oMLX başlatılamadı (menü çubuğundaki oMLX simgesinden başlatmayı dene)"}


def _hf_files(repo):
    meta = _get(f"https://huggingface.co/api/models/{repo}?blobs=true", timeout=20)
    return [(f["rfilename"], f.get("size") or 0) for f in meta.get("siblings") or []
            if f["rfilename"] not in (".gitattributes", "README.md") and "/" not in f["rfilename"]]


def _omlx_pull_worker(repo):
    dest = omlx_model_dir() / _mname(repo)
    part = dest.with_name(dest.name + ".indiriliyor")
    try:
        files = _hf_files(repo)
        total = sum(s for _, s in files)
        with _LOCK:
            _PULL.update({"total": total, "status": "indiriliyor"})
        part.mkdir(parents=True, exist_ok=True)
        done = 0
        for name, size in files:
            out = part / name
            if out.exists() and out.stat().st_size == size and size:  # yarim kalan indirme kaldigi yerden devam eder
                done += size
                continue
            req = urllib.request.Request(f"https://huggingface.co/{repo}/resolve/main/{name}", headers={"User-Agent": "Daypad"})
            with urllib.request.urlopen(req, timeout=60) as r, open(out, "wb") as fh:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    with _LOCK:
                        _PULL["done"], _PULL["t"] = done, time.time()
        part.rename(dest)
        with _LOCK:
            _PULL["status"] = "oMLX modeli tanıyor"
        mid = dest.name
        if not omlx_start().get("ok"):
            raise RuntimeError("oMLX çalışmıyor")
        if not _omlx_has(mid):
            try:  # anahtar tanimli degilse yeniden tarama yeterli
                urllib.request.urlopen(urllib.request.Request(_omlx_url() + "/admin/api/reload", method="POST", data=b"{}",
                                                              headers={"Content-Type": "application/json"}), timeout=30)
            except Exception:
                pass
            if not _omlx_has(mid):
                omlx_start(restart=True)
    except Exception as e:
        with _LOCK:
            _PULL["error"] = str(e)[:300]
    finally:
        with _LOCK:
            _PULL["running"] = False
            if not _PULL["error"]:
                _PULL["status"] = "success"


def _omlx_has(mid):
    for _ in range(10):
        try:
            if any(m.get("id") == mid for m in _get(_omlx_url() + "/v1/models").get("data") or []):
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


def omlx_pull(repo):
    if repo not in {m["id"] for m in MLX_MODELS}:
        raise ValueError("geçersiz model")
    if not (omlx_bin() or OMLX_APP.exists()):
        raise RuntimeError("Önce oMLX'i kur")
    with _LOCK:
        if _PULL["running"]:
            return dict(_PULL)
        _PULL.update({"model": _mname(repo), "engine": "omlx", "status": "başlıyor", "done": 0, "total": 0, "error": "",
                      "running": True, "t": time.time()})
    threading.Thread(target=_omlx_pull_worker, args=(repo,), daemon=True).start()
    return progress()


def omlx_base_url():
    return _omlx_url() + "/v1"
