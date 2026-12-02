#!/usr/bin/env python3
"""duzen — Mac masaustu/indirilenler duzenleyici + her seyi bulan arama.

Komutlar:
  duzen plan                 Tasima planini cikarir ve onizlemeyi gosterir (hicbir sey tasinmaz)
  duzen apply [PLAN]         En son (veya verilen) plani uygular — sadece tasir, asla silmez
  duzen undo [BATCH]         Son (veya verilen) uygulamayi geri alir
  duzen history              Gecmis uygulamalari listeler
  duzen index [--no-ocr]     Arama indeksini gunceller (artimli)
  duzen search SORGU...      Isim/klasor/icerik icinde arar (Turkce karakter duyarsiz)
  duzen open N               Son aramadaki N. sonucu acar (-r: Finder'da goster)
  duzen note METIN [-o]      Apple Notes'a hizli not ekler (ilk satir baslik)
  duzen pin N / unpin N      Sonucu sabitler / sabiti kaldirir
  duzen favs                 Sabitlenenler + son notlar + son dosyalar
  duzen ui [--restart]       Arayuzu acar (dosyalar + notlar + terminal tek pencerede)
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import unicodedata
import zipfile
from html import unescape
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
TEXTRACT = APP_DIR / "bin" / "textract"
APP_NAME = "Daypad"
# Kullaniciya ozel veri klasoru: macOS ~/Library/Application Support, Windows %APPDATA%, Linux ~/.local/share
if sys.platform == "darwin":
    _AS = Path.home() / "Library" / "Application Support"
elif sys.platform == "win32":
    _AS = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
else:
    _AS = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
_env_data = os.environ.get("DAYPAD_DATA_DIR") or os.environ.get("DUZEN_DATA_DIR")
# eski kurulumlar (Duzen adiyla) verilerini yerinde kullanmaya devam eder; yeni kurulumlar Daypad klasorunu kullanir
DATA_DIR = Path(_env_data) if _env_data else ((_AS / "Duzen") if (_AS / "Duzen").exists() and not (_AS / "Daypad").exists() else _AS / "Daypad")
PLANS_DIR = DATA_DIR / "plans"
JOURNAL_DIR = DATA_DIR / "journal"
DB_FILE = DATA_DIR / "index.db"
LAST_SEARCH = DATA_DIR / "last-search.json"
USER_RULES = DATA_DIR / "rules.json"
DEFAULT_RULES = APP_DIR / "rules.default.json"
SETTINGS_FILE = DATA_DIR / "settings.json"
DEFAULT_ROOT = (Path.home() / "Duzen") if (Path.home() / "Duzen").exists() and not (Path.home() / "Daypad").exists() else Path.home() / "Daypad"


def _cfg_root():
    """Kullanicinin sihirbazda/ayarlarda sectigi Daypad klasoru (yoksa varsayilan ~/Daypad)."""
    try:
        r = (json.loads(SETTINGS_FILE.read_text(encoding="utf-8")).get("folders") or {}).get("root") or ""
        return Path(r) if r and os.path.isabs(r) else None
    except (OSError, ValueError, AttributeError):
        return None


ROOT_DIR = _cfg_root() or DEFAULT_ROOT
VAULT_IMG = ROOT_DIR / ("Kasa.sparsebundle" if sys.platform == "darwin" else "Kasa.dpvault")
VAULT_VOL = "DuzenKasa" if ROOT_DIR.name == "Duzen" else "DaypadKasa"
VAULT_PREFIX = "@kasa/"

HOME = Path.home()


# ---------------------------------------------------------------- yardimcilar

def fold(s):
    """Turkce/aksan duyarsiz, kucuk harf. 'Kayıt Şİldirme' -> 'kayit sildirme'."""
    s = s.replace("ı", "i").replace("İ", "i").replace("I", "i")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.lower()


def nfc(s):
    return unicodedata.normalize("NFC", s)


_UDIRS = None


def user_dirs():
    """{"Desktop": Path, "Downloads": Path, "Documents": Path} — isletim sisteminin bildirdigi gercek yerler."""
    global _UDIRS
    if _UDIRS is None:
        try:
            import host
            _UDIRS = host.user_dirs()
        except Exception:
            _UDIRS = {k: HOME / k for k in ("Desktop", "Downloads", "Documents")}
    return _UDIRS


def expand(p):
    s = str(p)
    for k, real in user_dirs().items():
        for pre in ("~/" + k, "~\\" + k):
            if s == pre or s.startswith(pre + "/") or s.startswith(pre + "\\"):
                rest = s[len(pre) + 1:]
                return real / rest if rest else real
    return Path(os.path.expanduser(s))


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def tilde(p):
    s = str(p)
    # OneDrive'a yonlendirilmis Masaustu gibi klasorler yine ~/Desktop olarak gosterilir (expand geri cevirir)
    for k, real in sorted(user_dirs().items(), key=lambda kv: -len(str(kv[1]))):
        r = str(real)
        if r != str(HOME / k) and (s == r or s.startswith(r + os.sep)):
            return "~/" + k + s[len(r):].replace(os.sep, "/")
    h = str(HOME)
    if s == h or s.startswith(h + os.sep):
        return "~" + s[len(h):].replace(os.sep, "/")
    return s


def sha256(path, limit=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def dir_size(p):
    total = 0
    for root, _, files in os.walk(p):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def load_rules():
    f = USER_RULES if USER_RULES.exists() else DEFAULT_RULES
    with open(f, encoding="utf-8") as fh:
        cfg = json.load(fh)
    fo = load_settings().get("folders") or {}
    if fo.get("root"):
        cfg["dest_root"] = str(ROOT_DIR)
    if fo.get("sources"):
        cfg["sources"] = list(fo["sources"])
    return cfg


def set_root(p):
    """Daypad klasorunu degistirir (dosya tasimaz; yeni klasor bos baslar)."""
    global ROOT_DIR, VAULT_IMG, VAULT_VOL, _VAULT
    ROOT_DIR = Path(p)
    VAULT_IMG = ROOT_DIR / ("Kasa.sparsebundle" if sys.platform == "darwin" else "Kasa.dpvault")
    VAULT_VOL = "DuzenKasa" if ROOT_DIR.name == "Duzen" else "DaypadKasa"
    _VAULT = None


def extra_roots():
    return [Path(x) for x in (load_settings().get("folders") or {}).get("extra_roots") or [] if x and os.path.isabs(x)]


# ---------------------------------------------------------------- ayarlar

def _load_org():
    """Kurulum sürümünün kurum profili (edition.json). Yoksa genel (kuruma özel hiçbir şey yok)."""
    for p in (APP_DIR / "edition.json", APP_DIR / "profiles" / "generic.json"):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return {"edition": "generic", "links": []}


ORG = _load_org()
_ORG_ED = ORG.get("edition", "generic") != "generic"
# Eklentiler: kodu pakette durur, kapaliyken ne arayuzde gorunur ne de arka planda calisir.
# Kurum surumunde acik gelir; genel surumde Slack ve Muzik kapali baslar (sihirbaz sorar).
ADDONS = ("slack", "music", "mail", "calendar")

DEFAULT_SETTINGS = {
    "onboarded": False,
    # root: Daypad klasoru (bos = ~/Daypad) · sources: Duzenle'nin baktigi klasorler (bos = kurallardaki)
    # extra_roots: ev klasoru disinda arama/gezinme icin izin verilen diskler/klasorler
    "folders": {"root": "", "sources": [], "extra_roots": []},
    "lang": "",  # bos: eski kurulum Turkce, yeni kurulumda sihirbaz sorar
    "profile": {"name": "", "avatar": "frog", "emoji": "🙂"},
    "assistant": {"name": "Asistan", "enabled": True, "chatty": True},
    "theme": {"accent": "#7cb518", "mode": "auto", "hero": "gradient"},
    "privacy": {"share_mode": False, "private_categories": ["Kisisel"], "auto_lock_min": 10, "hidden_recent": [], "recent_files": True,
                "blur_notes": True, "hide_snippets": True, "read_contents": True, "auto_share": True},
    "categories": {},
    "web": {"engine": "google"},
    "terminal": {"mode": "embedded"},
    "mail": {"autolaunch": False, "undo_seconds": 3},
    "organize": {"notify": "daily", "time": "17:30", "threshold": 5},
    "org": ORG,
    "ai": {"enabled": True, "model": "", "about": ""},
    # Posta/Takvim Apple uygulamalarina bagli: yalnizca macOS'ta varsayilan acik
    "addons": {"slack": _ORG_ED, "music": _ORG_ED, "mail": sys.platform == "darwin", "calendar": sys.platform == "darwin"},
}


_I18N = {}


def tr(text, settings=None):
    """Sunucunun urettigi metni secili dile cevirir (ui/i18n/<dil>.json); Turkce ya da sozlukte yoksa aynen doner."""
    lang = (settings or load_settings()).get("lang") or "tr"
    if lang == "tr" or not text:
        return text
    if lang not in _I18N:
        try:
            d = json.loads((APP_DIR / "ui" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
            pats = []
            for k, v in d.get("patterns", []):
                rx = re.escape(k)
                rx = re.sub(r"\\\{\d+\\\}", "(.+?)", rx)
                pats.append((re.compile("^" + rx + "$"), v))
            _I18N[lang] = (d.get("exact", {}), pats)
        except (OSError, ValueError):
            _I18N[lang] = ({}, [])
    exact, pats = _I18N[lang]
    k = " ".join(str(text).split())
    if k in exact:
        return exact[k]
    for rx, v in pats:
        m = rx.match(k)
        if m:
            return re.sub(r"\{(\d+)\}", lambda x: m.group(int(x.group(1)) + 1), v)
    return text


def addon_on(name, settings=None):
    return bool((settings or load_settings()).get("addons", {}).get(name, False))


def _merge(base, patch):
    out = dict(base)
    for k, v in (patch or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_settings():
    try:
        user = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        user = {}
    return _merge(DEFAULT_SETTINGS, user)


def save_settings(patch):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        cur = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cur = {}
    cur = _merge(cur, patch)
    SETTINGS_FILE.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    return _merge(DEFAULT_SETTINGS, cur)


def is_private(category, settings=None):
    """'Kisisel/CV' ve 'Kopyalar/Kisisel/CV' -> kasaya gider."""
    settings = settings or load_settings()
    cat = category[len("Kopyalar/"):] if category.startswith("Kopyalar/") else category
    return any(cat == p or cat.startswith(p.rstrip("/") + "/") for p in settings["privacy"]["private_categories"])


# ---------------------------------------------------------------- kasa (AES-256 sifreli disk imaji)

_VAULT = None


def vault():
    """Platformun kasasi (host.Vault): Mac'te sifreli disk imaji, Windows/Linux'ta Daypad'in kendi kasasi."""
    global _VAULT
    if _VAULT is None:
        import host
        _VAULT = host.Vault(VAULT_IMG, VAULT_VOL)
    return _VAULT


def vault_mount():
    """Kasa acik ise baglama noktasi (ya da acik klasor), degilse None."""
    return vault().mounted()


def resolve_dst(dst, mount=None):
    if not dst.startswith(VAULT_PREFIX):
        return dst
    mount = mount if mount is not None else vault_mount()
    return os.path.join(mount, dst[len(VAULT_PREFIX):]) if mount else None


DUP_RE = re.compile(r"^(.+?)\s?\(\d+\)$")


def canonical_names(name):
    """'X(1) (1).pdf' -> ['X(1).pdf', 'X.pdf'] — sondan birer '(n)' soyarak olasi asillar."""
    stem, ext = os.path.splitext(name)
    out = []
    while True:
        m = DUP_RE.match(stem)
        if not m:
            return out
        stem = m.group(1).rstrip()
        out.append(stem + ext)


# ---------------------------------------------------------------- planlama

def rule_matches(rule, folded_name, ext, source_label):
    if "source" in rule and rule["source"] != source_label:
        return False
    if "ext" in rule and ext not in rule["ext"]:
        return False
    if "name" in rule and not any(re.search(rx, folded_name) for rx in rule["name"]):
        return False
    return True


def custom_rules(settings=None):
    """Kullanicinin kendi kurallari: [{kw, dest}] — adinda kw gecen dosyalar dest klasorune (ilk eslesen)."""
    out = []
    for r in ((settings or load_settings()).get("folders") or {}).get("custom_rules") or []:
        kw, dest = fold(nfc(str(r.get("kw") or ""))).strip(), str(r.get("dest") or "")
        if kw and dest and os.path.isabs(dest):
            out.append({"kw": kw, "dest": dest})
    return out


def custom_match(rules, name):
    fn = fold(nfc(name))
    return next((r for r in rules if r["kw"] in fn), None)


def classify(rules_list, name, ext, source_label):
    fn = fold(nfc(name))
    for r in rules_list:
        if rule_matches(r, fn, ext, source_label):
            return r["to"]
    return None


# ---------------------------------------------------------------- gizli bilgi sansürü (indeks ve yapay zekâ)
_SECRET_RX = [
    re.compile(r"-----begin [a-z ]*private key-----.*?-----end [a-z ]*private key-----", re.S | re.I),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[a-z0-9]{20,}", re.I),
    re.compile(r"\bgithub_pat_[a-z0-9_]{20,}", re.I),
    re.compile(r"\bglpat-[a-z0-9_\-]{16,}", re.I),
    re.compile(r"\bxox[abposr]-[a-z0-9\-]{10,}", re.I),
    re.compile(r"\b(?:sk|rk)-(?:ant-|proj-|live-|test-)?[a-z0-9_\-]{20,}", re.I),
    re.compile(r"\bakia[0-9a-z]{16}\b", re.I),
    re.compile(r"\baiza[0-9a-z_\-]{30,}", re.I),
    re.compile(r"\bhvs\.[a-z0-9_\-]{20,}", re.I),
    re.compile(r"\beyj[a-z0-9_\-]{8,}\.[a-z0-9_\-]{8,}\.[a-z0-9_\-]{8,}", re.I),
]
_KV_RX = re.compile(r"((?:password|passwd|pwd|parola|sifre|şifre|secret|token|api[_-]?key|apikey|access[_-]?key|"
                    r"client[_-]?secret|auth(?:orization)?)\s*[:=]\s*[\"']?|\bbearer\s+)([^\s\"',;]{6,})", re.I)
_LONG_RX = re.compile(r"[a-z0-9+/_\-=]{32,}", re.I)
_FLAG_RX = re.compile(r"(--?(?:password|passwd|pass|token|secret|api-?key|access-?key|client-?secret)[ =]+)([^\s\"']{6,})", re.I)
_ENV_RX = re.compile(r"(\b[a-z0-9_]*(?:key|token|secret|password|passwd|pass|pwd)[a-z0-9_]*\s*=\s*[\"']?)([^\s\"',;]{6,})", re.I)
MASK = "[gizli]"


def _long(m):
    s = m.group(0)
    if re.fullmatch(r"[a-z]{32,}", s, re.I):
        return MASK  # ayiricisiz 32+ harf: dogal dilde olmaz, anahtar
    if s.count("/") >= 2 or not re.search(r"\d", s) or not re.search(r"[a-z]", s, re.I) or s.count("_") + s.count("-") >= 3:
        return s  # yol, sayi dizisi, metrik/sunucu adi (cok parcali) -> dokunma
    return MASK


def redact(text):
    """Parola, token, anahtar benzeri degerleri [gizli] ile degistirir. Metnin geri kalanina dokunmaz."""
    if not text:
        return text
    for rx in _SECRET_RX:
        text = rx.sub(MASK, text)
    text = _KV_RX.sub(lambda m: m.group(1) + MASK, text)
    text = _FLAG_RX.sub(lambda m: m.group(1) + MASK, text)
    text = _ENV_RX.sub(lambda m: m.group(1) + MASK, text)
    return _LONG_RX.sub(_long, text)


def reads_contents(settings=None):
    return (settings or load_settings()).get("privacy", {}).get("read_contents", True)


def sanitize_index(clear=False):
    """Indeksteki icerikleri sansurle; kasaya gidecek dosyalarin icerigini sil. clear=True: tum icerikleri sil (icerik okuma kapatilinca)."""
    c = db()
    cfg, st = load_rules(), load_settings()
    n_red = n_priv = 0
    rows = c.execute("SELECT f.rowid, f.fname, f.fpath, f.content, x.path FROM fts f JOIN files x ON x.id=f.rowid").fetchall()
    for rid, fn, fp, content, path in rows:
        new = content or ""
        if new and clear:
            new = ""
        elif new and not path.startswith("notes:") and private_path(path, cfg, st):
            new, n_priv = "", n_priv + 1
        elif new:
            r = redact(new)
            if r != new:
                new, n_red = r, n_red + 1
        if new != (content or ""):
            c.execute("DELETE FROM fts WHERE rowid=?", (rid,))
            c.execute("INSERT INTO fts(rowid, fname, fpath, content) VALUES(?,?,?,?)", (rid, fn, fp, new))
    for fid, name in c.execute("SELECT id, name FROM files WHERE path LIKE 'notes:%'").fetchall():
        r = redact(name or "")
        if r != (name or ""):
            c.execute("UPDATE files SET name=?, fname=? WHERE id=?", (r, fold(r), fid))
            row = c.execute("SELECT fpath, content FROM fts WHERE rowid=?", (fid,)).fetchone()
            if row:
                c.execute("DELETE FROM fts WHERE rowid=?", (fid,))
                c.execute("INSERT INTO fts(rowid, fname, fpath, content) VALUES(?,?,?,?)", (fid, re.sub(r"[_\-.]+", " ", fold(r)), row[0], row[1]))
            n_red += 1
    c.commit()
    c.execute("VACUUM")
    return {"redacted": n_red, "private_cleared": n_priv, "total": len(rows)}


def load_list(fname):
    try:
        v = json.loads((DATA_DIR / fname).read_text(encoding="utf-8"))
        return v if isinstance(v, list) else []
    except (OSError, ValueError):
        return []


def save_list(fname, items):
    (DATA_DIR / fname).write_text(json.dumps(sorted(set(items)), ensure_ascii=False), encoding="utf-8")


def build_plan():
    cfg = load_rules()
    settings = load_settings()
    mount = vault_mount()
    dest_root = expand(cfg["dest_root"])
    my_rules = custom_rules(settings)
    protected = {str(expand(p["path"])): p["why"] for p in cfg.get("protected", [])}
    ignore = [re.compile(x) for x in cfg.get("ignore_names", [])]
    keep_set = set(load_list("organize-ignore.json"))   # kullanicinin "yerinde birak, bir daha onerme" dedikleri
    now_set = set(load_list("organize-now.json"))       # "2 saat bekleme, simdi duzenle" dedikleri

    items = []  # her biri: dict(src, dst?, kind, category, note, size, is_dir)
    for src_s in cfg["sources"]:
        src_dir = expand(src_s)
        # etiket ayardaki addan (Desktop/Downloads): klasor OneDrive'da 'Masaüstü' olsa da kurallar ayni calisir
        label = src_s.replace("\\", "/").rstrip("/").split("/")[-1] if src_s.startswith("~") else src_dir.name
        try:
            entries = sorted(os.listdir(src_dir), key=lambda s: fold(nfc(s)))
        except PermissionError:
            print(f"!! {src_dir} okunamadi (Tam Disk Erisimi gerekli olabilir)", file=sys.stderr)
            continue
        except OSError:  # klasor yok (orn. bu bilgisayarda Masaustu baska yerde): digerleriyle devam et
            print(f"!! {src_dir} bulunamadi, atlandi", file=sys.stderr)
            continue
        names_here = {nfc(e) for e in entries}
        for e in entries:
            name = nfc(e)
            p = src_dir / e
            fn = fold(name)
            if fn in ("desktop.ini", "thumbs.db", ".ds_store") or any(rx.search(fn) for rx in ignore):
                continue  # isletim sisteminin gizli dosyalari asla onerilmez
            is_dir = p.is_dir() and not p.is_symlink()
            ext = "" if is_dir and not name.endswith(".app") else os.path.splitext(name)[1].lstrip(".").lower()
            try:
                size = dir_size(p) if is_dir else p.stat().st_size
            except OSError:
                size = 0
            it = {"src": str(p), "name": name, "source": label, "is_dir": is_dir, "size": size}

            if str(p) in keep_set:
                it.update(kind="keep", note="senin isteğinle yerinde — bir daha önerilmez", user_keep=True)
                items.append(it)
                continue

            if str(p) in protected:
                it.update(kind="keep", note="korumali: " + protected[str(p)])
                items.append(it)
                continue

            guard_h = cfg.get("recent_guard_hours", 0)
            try:
                age_h = (dt.datetime.now().timestamp() - p.stat().st_mtime) / 3600
            except OSError:
                age_h = 1e9
            if age_h < guard_h and str(p) not in now_set:
                it.update(kind="keep", note=f"son {guard_h} saatte degisti — uzerinde calisiyor olabilirsin, dokunulmadi", recent=True)
                if not is_dir:  # yeni gelen: kurallara gore nereye gidecegini simdiden goster
                    pc = classify(cfg["rules"], name, ext, label)
                    if pc:
                        it.update(predict=pc, predict_private=is_private(pc, settings))
                items.append(it)
                continue

            if is_dir:
                cat = classify(cfg["folders"]["rules"], name, ext, label)
                if not cat:
                    it.update(kind="keep", note="klasor — yerinde kaliyor")
                    items.append(it)
                    continue
            else:
                cr = custom_match(my_rules, name)
                if cr:
                    if os.path.normcase(os.path.abspath(cr["dest"])) == os.path.normcase(os.path.abspath(str(src_dir))):
                        it.update(kind="keep", note="kendi kuralın: zaten hedef klasörde")
                    else:
                        it.update(kind="move", category="Kuralın/" + (Path(cr["dest"]).name or cr["dest"]), dst=str(Path(cr["dest"]) / name),
                                  custom=cr["dest"], note=f"kendi kuralın: adında “{cr['kw']}” geçiyor")
                    items.append(it)
                    continue
                # zip'in acilmis klasoru yaninda duruyorsa -> arsiv
                stem = os.path.splitext(name)[0]
                if ext == "zip" and stem in names_here and (src_dir / stem).is_dir():
                    cat = "Arsiv/Acilmis-Zipler"
                    it["note"] = f"acilmis hali: {stem}/"
                else:
                    cat = classify(cfg["rules"], name, ext, label)
                    if not cat:
                        it.update(kind="unmatched", note="kural yok — yerinde kaliyor")
                        items.append(it)
                        continue

                # birebir kopya kontrolu: 'X (1).pdf' ve 'X.pdf' ayni icerik
                for canon in canonical_names(name):
                    if canon not in names_here:
                        continue
                    try:
                        if sha256(p) == sha256(src_dir / canon):
                            it["note"] = f"birebir kopyasi: {canon}"
                            cat = "Kopyalar/" + cat
                            break
                    except OSError:
                        pass

            if is_private(cat, settings):
                it.update(kind="move", category=cat, dst=VAULT_PREFIX + cat + "/" + name, private=True)
            else:
                it.update(kind="move", category=cat, dst=str(dest_root / cat / name))
            items.append(it)

    # hedef cakismalarini coz (asla ustune yazma)
    taken = set()
    for it in items:
        if it["kind"] != "move":
            continue
        dst = Path(it["dst"])
        cand = dst

        def occupied(c):
            real = resolve_dst(str(c), mount)
            return str(c).lower() in taken or (real is not None and os.path.exists(real))
        n = 0
        while occupied(cand):
            n += 1
            suffix = f" ({it['source']})" if n == 1 else f" ({it['source']} {n})"
            stem, ext = (dst.name, "") if it["is_dir"] else os.path.splitext(dst.name)
            cand = dst.with_name(stem + suffix + ext)
        if cand != dst:
            it["note"] = (it.get("note", "") + "; " if it.get("note") else "") + f"ad cakismasi -> {cand.name}"
        it["dst"] = str(cand)
        taken.add(str(cand).lower())

    plan = {
        "created": dt.datetime.now().isoformat(timespec="seconds"),
        "dest_root": str(dest_root),
        "items": items,
        "vault": {"exists": vault().exists(), "unlocked": bool(mount)},
    }
    return plan


def write_preview(plan, out_md):
    items = plan["items"]
    moves = [i for i in items if i["kind"] == "move"]
    keeps = [i for i in items if i["kind"] != "move"]
    lines = [
        f"# Daypad — tasima onizlemesi ({plan['created']})",
        "",
        f"Hedef: `{tilde(plan['dest_root'])}`  ·  Tasinacak: **{len(moves)}** oge ({human(sum(i['size'] for i in moves))})"
        f"  ·  Yerinde kalan: **{len(keeps)}**  ·  Silinen: **0**",
        "",
    ]
    by_cat = {}
    for i in moves:
        by_cat.setdefault(i["category"], []).append(i)
    for cat in sorted(by_cat):
        group = by_cat[cat]
        lines.append(f"## {cat}  ({len(group)} oge, {human(sum(i['size'] for i in group))})")
        for i in group:
            mark = "📁 " if i["is_dir"] else ""
            note = f"  — _{i['note']}_" if i.get("note") else ""
            lines.append(f"- {mark}`{i['source']}/{i['name']}`{note}")
        lines.append("")
    lines.append("## Yerinde kalanlar")
    for i in keeps:
        mark = "📁 " if i["is_dir"] else ""
        lines.append(f"- {mark}`{i['source']}/{i['name']}` — {i['note']}")
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def save_plan(plan):
    PLANS_DIR.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    pj = PLANS_DIR / f"plan-{ts}.json"
    pm = PLANS_DIR / f"plan-{ts}.md"
    pj.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    write_preview(plan, pm)
    return pj, pm


def cmd_plan(args):
    plan = build_plan()
    pj, pm = save_plan(plan)
    moves = [i for i in plan["items"] if i["kind"] == "move"]
    cats = {}
    for i in moves:
        top = i["category"]
        cats.setdefault(top, [0, 0])
        cats[top][0] += 1
        cats[top][1] += i["size"]
    print(f"Plan: {pj}\nOnizleme: {pm}\n")
    for c in sorted(cats):
        print(f"  {c:<55} {cats[c][0]:>4} oge  {human(cats[c][1]):>9}")
    keeps = [i for i in plan["items"] if i["kind"] != "move"]
    print(f"\nTasinacak {len(moves)} oge, yerinde kalan {len(keeps)} oge, silinecek 0.")
    print("Uygulamak icin: duzen apply")


# ---------------------------------------------------------------- uygulama / geri alma

def latest(dirp, pattern):
    files = sorted(dirp.glob(pattern))
    return files[-1] if files else None


def safe_move(src, dst):
    """Ayni diskte rename. Farkli diskte (kasa): kopyala -> boyut dogrula -> kaynagi kaldir."""
    try:
        os.rename(src, dst)
        return
    except OSError as e:
        if e.errno != 18:  # EXDEV degilse gercek hata
            raise
    if os.path.isdir(src):
        shutil.copytree(src, dst, symlinks=True)
        if dir_size(src) != dir_size(dst):
            shutil.rmtree(dst, ignore_errors=True)
            raise OSError("kopya dogrulanamadi")
        shutil.rmtree(src)
    else:
        shutil.copy2(src, dst)
        if os.path.getsize(src) != os.path.getsize(dst):
            os.unlink(dst)
            raise OSError("kopya dogrulanamadi")
        os.unlink(src)


def apply_moves(moves, log=print):
    """Plan ogelerini tasir. Asla silmez, asla ustune yazmaz. Her tasima gunluge yazilir."""
    JOURNAL_DIR.mkdir(parents=True, exist_ok=True)
    batch = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    jf = JOURNAL_DIR / f"batch-{batch}.jsonl"
    done, skipped, to_vault = 0, [], 0
    mount = vault_mount()
    with open(jf, "a", encoding="utf-8") as j:
        for i in moves:
            src = Path(i["src"])
            real = resolve_dst(i["dst"], mount)
            if real is None:
                skipped.append({"src": str(src), "why": "kasa kilitli"})
                continue
            dst = Path(real)
            if not src.exists():
                skipped.append({"src": str(src), "why": "artik yok"})
                continue
            if dst.exists():
                skipped.append({"src": str(src), "why": "hedef dolu"})
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                safe_move(str(src), str(dst))
            except OSError as e:
                skipped.append({"src": str(src), "why": f"hata: {e}"})
                continue
            j.write(json.dumps({"src": str(src), "dst": str(dst), "vault": i["dst"].startswith(VAULT_PREFIX)},
                               ensure_ascii=False) + "\n")
            j.flush()
            done += 1
            to_vault += i["dst"].startswith(VAULT_PREFIX)
    for s_ in skipped:
        log(f"  atlandi ({s_['why']}): {tilde(s_['src'])}")
    if done == 0 and jf.exists():
        jf.unlink()
    return {"batch": batch, "done": done, "skipped": skipped, "to_vault": to_vault}


def cmd_apply(args):
    pj = Path(args.plan) if args.plan else latest(PLANS_DIR, "plan-*.json")
    if not pj:
        sys.exit("Plan yok. Once: duzen plan")
    plan = json.loads(pj.read_text(encoding="utf-8"))
    moves = [i for i in plan["items"] if i["kind"] == "move"]
    if not args.yes:
        ans = input(f"{pj.name}: {len(moves)} oge tasinacak (silme yok). Devam? [e/H] ")
        if ans.strip().lower() not in ("e", "evet", "y", "yes"):
            sys.exit("Iptal edildi.")
    r = apply_moves(moves)
    print(f"Tasindi: {r['done']}, atlandi: {len(r['skipped'])}. Geri almak icin: duzen undo {r['batch']}")


def undo_batch(batch=None, log=print):
    jf = JOURNAL_DIR / f"batch-{batch}.jsonl" if batch else latest(JOURNAL_DIR, "batch-*.jsonl")
    if not jf or not jf.exists():
        raise FileNotFoundError("Geri alinacak islem yok.")
    recs = [json.loads(l) for l in jf.read_text(encoding="utf-8").splitlines() if l.strip()]
    back, failed = 0, []
    for r in reversed(recs):
        src, dst = Path(r["src"]), Path(r["dst"])
        if dst.exists() and not src.exists():
            src.parent.mkdir(parents=True, exist_ok=True)
            safe_move(str(dst), str(src))
            back += 1
        else:
            failed.append(str(dst))
            log(f"  geri alinamadi: {tilde(dst)}")
    jf.rename(jf.with_suffix(".undone"))
    return {"back": back, "total": len(recs), "failed": failed}


def cmd_undo(args):
    try:
        r = undo_batch(args.batch)
    except FileNotFoundError as e:
        sys.exit(str(e))
    print(f"Geri alindi: {r['back']}/{r['total']}")


def history():
    out = []
    if not JOURNAL_DIR.exists():
        return out
    for f in sorted(JOURNAL_DIR.glob("batch-*"), reverse=True):
        recs = [json.loads(l) for l in open(f, encoding="utf-8") if l.strip()]
        out.append({"batch": f.stem.replace("batch-", ""), "count": len(recs),
                    "undone": f.suffix == ".undone", "sample": [os.path.basename(r["dst"]) for r in recs[:6]]})
    return out


def cmd_history(args):
    for h in history():
        print(f"  {h['batch']:<18} {h['count']:>4} oge  {'geri alindi' if h['undone'] else 'aktif'}")


# ---------------------------------------------------------------- arama indeksi

def index_roots():
    """Aramaya giren yerler: Daypad klasoru, Masaustu/Indirilenler/Belgeler ve kullanicinin izin verdigi diskler."""
    out, seen = [], set()
    for r in [ROOT_DIR, expand("~/Desktop"), expand("~/Downloads"), expand("~/Documents")] + extra_roots():
        k = os.path.normcase(str(r))
        if k not in seen:
            seen.add(k)
            out.append(Path(r))
    return out
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".terraform", ".cache",
             "build", "dist", "target", ".next", ".idea", ".vscode", "Library", ".Trash", "vendor",
             # bir diskin tamamina izin verilirse sistem klasorleri taranmaz
             "Windows", "Program Files", "Program Files (x86)", "ProgramData", "AppData", "System Volume Information",
             "System", "Applications", "private", "usr", "bin", "sbin", "etc", "var", "proc", "sys", "dev", "boot", "snap"}
TEXT_EXTS = {"txt", "md", "csv", "tsv", "yml", "yaml", "json", "html", "htm", "xml", "py", "js", "ts",
             "go", "sh", "sql", "ini", "conf", "toml", "log", "scr", "lsp", "tf", "aspx", "rtf"}
OOXML = {"docx": r"word/(document|header\d*|footer\d*)\.xml", "pptx": r"ppt/slides/slide\d+\.xml",
         "xlsx": r"xl/(sharedStrings|worksheets/sheet\d+)\.xml"}
OCR_EXTS = {"png", "jpg", "jpeg", "heic", "tiff", "webp"}
MAX_TEXT = 200_000
TAG_RE = re.compile(r"<[^>]+>")


def db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    # timeout + WAL: arka planda indeks yazarken ana sayfa/arama okuyabilsin ("database is locked" olmasin)
    c = sqlite3.connect(DB_FILE, timeout=30)
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA busy_timeout=30000")
    except sqlite3.OperationalError:
        pass
    c.executescript("""
      CREATE TABLE IF NOT EXISTS files(
        id INTEGER PRIMARY KEY, path TEXT UNIQUE, name TEXT, fname TEXT, fpath TEXT,
        ext TEXT, size INTEGER, mtime REAL, is_dir INTEGER, content_done INTEGER DEFAULT 0, seen INTEGER);
      CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(fname, fpath, content, tokenize='unicode61');
      CREATE TABLE IF NOT EXISTS opens(path TEXT PRIMARY KEY, n INTEGER, last REAL);
    """)
    return c


def ooxml_text(p, ext):
    out = []
    try:
        with zipfile.ZipFile(p) as z:
            for n in z.namelist():
                if re.fullmatch(OOXML[ext], n):
                    out.append(TAG_RE.sub(" ", z.read(n).decode("utf-8", "ignore")))
                if sum(len(x) for x in out) > MAX_TEXT:
                    break
    except Exception:
        return ""
    return unescape(" ".join(out))


def plain_text(p, ext):
    try:
        with open(p, "rb") as f:
            raw = f.read(MAX_TEXT)
        t = raw.decode("utf-8", "ignore")
        if ext in ("html", "htm", "xml", "aspx"):
            t = unescape(TAG_RE.sub(" ", t))
        return t
    except Exception:
        return ""


def walk_roots():
    done = []
    for root in index_roots():
        if not root.exists() or any(str(root).startswith(str(d) + os.sep) for d in done):
            continue  # ayni agaci iki kez tarama
        done.append(root)
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith((".", "$"))
                           and not d.endswith((".app", ".sparsebundle", ".dpvault"))]
            for d in dirnames:
                yield Path(dirpath) / d, True
            for f in filenames:
                if f.startswith(".") or f.startswith("~$"):
                    continue
                yield Path(dirpath) / f, False


# ---------------------------------------------------------------- Apple Notes

NOTES_READ_JS = r'''
const N = Application("Notes"); const n = N.notes; let tr = [];
N.accounts().forEach(a => { try { tr = tr.concat(a.folders.byName("Recently Deleted").notes.id()); } catch (e) {} });
const T = new Set(tr), ids = n.id(), names = n.name(), md = n.modificationDate().map(d => d.toISOString()), pt = n.plaintext();
const k = ids.map(x => !T.has(x)), f = a => a.filter((_, i) => k[i]);
JSON.stringify({ids: f(ids), names: f(names), md: f(md), pt: f(pt)});
'''
NOTES_ADD_JS = r'''
function run(argv) {
  const N = Application("Notes");
  const esc = s => s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
  const lines = argv[0].split("\n");
  const body = "<div><b>" + esc(lines[0]) + "</b></div>" + lines.slice(1).map(l => "<div>" + (esc(l) || "<br>") + "</div>").join("");
  const note = N.Note({body: body});
  N.defaultAccount().defaultFolder().notes.push(note);
  return note.id();
}
'''
NOTES_SHOW_JS = r'''
function run(argv) { const N = Application("Notes"); N.notes.byId(argv[0]).show(); N.activate(); }
'''


def osa_js(script, *argv, timeout=120):
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e", script, *argv],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())
    return r.stdout.strip()


def notes_sync(c, stamp):
    """Apple Notes'taki notlari indekse 'notes:<id>' yoluyla ekler. Notlara yazmaz."""
    try:
        import notestore as NS  # Mac: Apple Notlar, diger: Daypad notlari
        d = NS.read_all()
    except Exception as e:
        print(f"Notlar okunamadi (izin gerekebilir): {e}", file=sys.stderr)
        # okuyamadiysak mevcut not kayitlarini silme
        c.execute("UPDATE files SET seen=? WHERE path LIKE 'notes:%'", (stamp,))
        return 0
    n_new = 0
    for nid, name, md, text in zip(d["ids"], d["names"], d["md"], d["pt"]):
        path = "notes:" + nid
        text = text or ""
        title = redact(nfc((name or text.split("\n", 1)[0] or "Adsiz not").strip())[:200])
        mtime = dt.datetime.fromisoformat(md.replace("Z", "+00:00")).timestamp()
        row = c.execute("SELECT id, mtime FROM files WHERE path=?", (path,)).fetchone()
        if row and row[1] == mtime:
            c.execute("UPDATE files SET seen=?, name=?, fname=? WHERE id=?", (stamp, title, fold(title), row[0]))
            continue
        if row:
            fid = row[0]
            c.execute("UPDATE files SET name=?, fname=?, size=?, mtime=?, seen=? WHERE id=?",
                      (title, fold(title), len(text), mtime, stamp, fid))
            c.execute("DELETE FROM fts WHERE rowid=?", (fid,))
        else:
            fid = c.execute("INSERT INTO files(path,name,fname,fpath,ext,size,mtime,is_dir,seen,content_done) "
                            "VALUES(?,?,?,?,?,?,?,0,?,1)",
                            (path, title, fold(title), "notlar notes", "note", len(text), mtime, stamp)).lastrowid
            n_new += 1
        c.execute("INSERT INTO fts(rowid, fname, fpath, content) VALUES(?,?,?,?)",
                  (fid, re.sub(r"[_\-.]+", " ", fold(title)), "notlar notes", fold(redact(text[:MAX_TEXT])) if reads_contents() else ""))
    # silinen (Son Silinenler'e giden) notlar indeksten cikar — okuma basariliysa
    gone = [r[0] for r in c.execute("SELECT id FROM files WHERE path LIKE 'notes:%' AND seen<?", (stamp,))]
    for fid in gone:
        c.execute("DELETE FROM fts WHERE rowid=?", (fid,))
        c.execute("DELETE FROM files WHERE id=?", (fid,))
    return n_new


def cmd_note(args):
    text = " ".join(args.text) if args.text else sys.stdin.read()
    text = text.strip()
    if not text:
        sys.exit("Bos not eklenmez.")
    import notestore as NS
    nid = NS.add(text)
    c = db()
    notes_sync(c, int(dt.datetime.now().timestamp()))
    c.commit()
    print(f"Not eklendi: {text.splitlines()[0][:60]}")
    if args.open:
        NS.show(nid)


def cmd_index(args):
    c = db()
    stamp = int(dt.datetime.now().timestamp())
    if not getattr(args, "no_notes", False):
        k = notes_sync(c, stamp)
        print(f"Notlar senkronlandi (yeni {k}).")
    else:
        c.execute("UPDATE files SET seen=? WHERE path LIKE 'notes:%'", (stamp,))
    need_ext = []  # textract (pdf/ocr) gerekenler
    new = changed = 0
    _cfg, _st = load_rules(), load_settings()
    read_ok = reads_contents(_st)
    for p, is_dir in walk_roots():
        try:
            st = p.stat()
        except OSError:
            continue
        sp = str(p)
        name = nfc(p.name)
        ext = "" if is_dir else p.suffix.lstrip(".").lower()
        row = c.execute("SELECT id, mtime, size FROM files WHERE path=?", (sp,)).fetchone()
        if row and row[1] == st.st_mtime and row[2] == (0 if is_dir else st.st_size):
            c.execute("UPDATE files SET seen=? WHERE id=?", (stamp, row[0]))
            continue
        fname = fold(name)
        fpath = fold(nfc(tilde(p.parent))).replace("/", " ")
        size = 0 if is_dir else st.st_size
        if row:
            c.execute("UPDATE files SET name=?, fname=?, fpath=?, ext=?, size=?, mtime=?, is_dir=?, content_done=0, seen=? WHERE id=?",
                      (name, fname, fpath, ext, size, st.st_mtime, int(is_dir), stamp, row[0]))
            fid = row[0]
            c.execute("DELETE FROM fts WHERE rowid=?", (fid,))
            changed += 1
        else:
            cur = c.execute("INSERT INTO files(path,name,fname,fpath,ext,size,mtime,is_dir,seen) VALUES(?,?,?,?,?,?,?,?,?)",
                            (sp, name, fname, fpath, ext, size, st.st_mtime, int(is_dir), stamp))
            fid = cur.lastrowid
            new += 1
        content = ""
        if read_ok and not is_dir and size < 50 * 1024 * 1024 and not private_path(sp, _cfg, _st):  # kasaya gidecekler okunmaz
            if ext in OOXML:
                content = ooxml_text(p, ext)
            elif ext in TEXT_EXTS:
                content = plain_text(p, ext)
            elif ext == "pdf" or (ext in OCR_EXTS and not args.no_ocr and size < 15 * 1024 * 1024):
                need_ext.append((fid, sp))
        # isimdeki _-. ayraclarini bosluga cevir ki 'tercih_listesi' -> 'tercih listesi' bulunsun
        fname_tok = re.sub(r"[_\-.]+", " ", fname)
        c.execute("INSERT INTO fts(rowid, fname, fpath, content) VALUES(?,?,?,?)",
                  (fid, fname_tok, fpath, fold(redact(content))))
    # silinen/tasinan dosyalari temizle
    gone = [r[0] for r in c.execute("SELECT id FROM files WHERE seen<>?", (stamp,))]
    for fid in gone:
        c.execute("DELETE FROM fts WHERE rowid=?", (fid,))
        c.execute("DELETE FROM files WHERE id=?", (fid,))
    c.commit()
    if gone:
        c.execute("INSERT INTO fts(fts) VALUES('optimize')")
        c.commit()
        c.execute("VACUUM")

    if need_ext and TEXTRACT.exists():
        print(f"PDF/gorsel icerigi okunuyor: {len(need_ext)} dosya...", flush=True)
        by_path = {sp: fid for fid, sp in need_ext}
        proc = subprocess.Popen([str(TEXTRACT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)
        proc.stdin.write("\n".join(sp for _, sp in need_ext) + "\n")
        proc.stdin.close()
        k = 0
        for line in proc.stdout:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            fid = by_path.get(rec["path"])
            if fid is None:
                continue
            row = c.execute("SELECT fname, fpath FROM fts WHERE rowid=?", (fid,)).fetchone()
            if row:
                c.execute("DELETE FROM fts WHERE rowid=?", (fid,))
                c.execute("INSERT INTO fts(rowid, fname, fpath, content) VALUES(?,?,?,?)",
                          (fid, row[0], row[1], fold(redact(rec["text"]))))
                c.execute("UPDATE files SET content_done=1 WHERE id=?", (fid,))
            k += 1
            if k % 50 == 0:
                c.commit()
                print(f"  {k}/{len(need_ext)}", flush=True)
        proc.wait()
        c.commit()
    total = c.execute("SELECT count(*) FROM files").fetchone()[0]
    print(f"Indeks: {total} oge (yeni {new}, degisen {changed}, kaldirilan {len(gone)}). {DB_FILE}")


def search(c, query, limit=20):
    toks = [t for t in re.split(r"[^\w]+", fold(query)) if t]
    if not toks:
        return []
    scores = {}

    # 1) FTS: kelime-basi eslesmeler, isim > klasor > icerik agirlikli
    fts_q = " AND ".join(f'"{t}"*' for t in toks)
    try:
        for fid, rank, snip in c.execute(
                "SELECT rowid, bm25(fts, 12.0, 4.0, 1.0), snippet(fts, 2, '[', ']', '…', 12) "
                "FROM fts WHERE fts MATCH ? ORDER BY 2 LIMIT 300", (fts_q,)):
            scores[fid] = [-rank, snip]
    except sqlite3.OperationalError:
        pass

    # 2) Isim icinde alt-dize: 'sildirme' -> 'kayitsildirme', 'b52' -> 'firma_b52_...'
    where = " AND ".join("fname LIKE ?" for _ in toks)
    for (fid,) in c.execute(f"SELECT id FROM files WHERE {where} LIMIT 300", [f"%{t}%" for t in toks]):
        s = scores.setdefault(fid, [0.0, ""])
        s[0] += 8.0

    if not scores:
        return []
    ids = list(scores)
    rows = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        q = f"SELECT f.id, f.path, f.name, f.is_dir, f.size, f.mtime, coalesce(o.n,0) FROM files f " \
            f"LEFT JOIN opens o ON o.path=f.path WHERE f.id IN ({','.join('?' * len(chunk))})"
        for r in c.execute(q, chunk):
            rows[r[0]] = r
    now = dt.datetime.now().timestamp()
    out = []
    for fid, (score, snip) in scores.items():
        r = rows.get(fid)
        if not r:
            continue
        _, path, name, is_dir, size, mtime, opens = r
        fn = fold(name)
        if all(t in fn for t in toks):
            score += 10.0  # tum kelimeler isimde
        if fold(query).strip() == os.path.splitext(fn)[0]:
            score += 10.0
        score += min(opens, 20) * 0.8  # sik actiklarin one ciksin
        age_days = (now - mtime) / 86400
        score += max(0.0, 3.0 - age_days / 30)  # yeni dosyalar hafif one
        out.append({"path": path, "name": name, "is_dir": bool(is_dir), "size": size, "mtime": mtime,
                    "score": round(score, 2), "snippet": snip if snip and "[" in snip else ""})
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def cmd_search(args):
    c = db()
    if c.execute("SELECT count(*) FROM files").fetchone()[0] == 0:
        print("Indeks bos, olusturuluyor...")
        cmd_index(argparse.Namespace(no_ocr=False))
    res = search(c, " ".join(args.query), args.n)
    LAST_SEARCH.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    if args.json:
        print(json.dumps(res, ensure_ascii=False))
        return
    if not res:
        print("Sonuc yok.")
        return
    print_results(res)
    print("\nAcmak icin: duzen open N   (Finder'da gostermek icin: duzen open N -r · sabitlemek icin: duzen pin N)")


def print_results(res, start=1):
    pins = set(load_pins())
    for k, r in enumerate(res, start):
        is_note = r["path"].startswith("notes:")
        icon = "📝" if is_note else "📁" if r["is_dir"] else "📄"
        star = " ★" if r["path"] in pins else ""
        when = dt.datetime.fromtimestamp(r["mtime"]).strftime("%d.%m.%Y %H:%M" if is_note else "%d.%m.%Y")
        print(f"{k:>2}. {icon} {r['name']}{star}")
        where = "Notlar" if is_note else tilde(os.path.dirname(r["path"]))
        print(f"      {where}  ·  {when}" + ("" if r["is_dir"] or is_note else f"  ·  {human(r['size'])}"))
        if r.get("snippet"):
            sn = re.sub(r"\.{3,}", "…", r["snippet"])
            sn = re.sub(r"\s+", " ", sn).strip()
            print(f"      » {sn[:160]}")


# ---------------------------------------------------------------- sabitlenenler / sik kullanilanlar

PINS_FILE = DATA_DIR / "pins.json"


def load_pins():
    try:
        return json.loads(PINS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def save_pins(p):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PINS_FILE.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")


def resolve_target(t):
    """'3' -> son listedeki 3. sonuc; aksi halde dosya yolu."""
    if t.isdigit():
        res = json.loads(LAST_SEARCH.read_text(encoding="utf-8")) if LAST_SEARCH.exists() else []
        k = int(t)
        if not (1 <= k <= len(res)):
            sys.exit("Gecersiz numara; once duzen search / duzen favs")
        return res[k - 1]["path"]
    if t.startswith("notes:"):
        return t
    p = expand(t).resolve()
    if not p.exists():
        sys.exit(f"Bulunamadi: {t}")
    return str(p)


def cmd_pin(args):
    pins = load_pins()
    path = resolve_target(args.target)
    if path in pins:
        print("Zaten sabitli.")
        return
    pins.append(path)
    save_pins(pins)
    print(f"Sabitlendi ({len(pins)}): {path}")


def cmd_unpin(args):
    pins = load_pins()
    path = resolve_target(args.target)
    if path not in pins:
        sys.exit("Sabitli degil.")
    pins.remove(path)
    save_pins(pins)
    print(f"Sabit kaldirildi: {path}")


def row_dict(r):
    return {"path": r[0], "name": r[1], "is_dir": bool(r[2]), "size": r[3], "mtime": r[4], "snippet": ""}


def private_path(path, cfg=None, settings=None):
    """Kaynak klasordeki (Desktop/Downloads) bir dosya kurallara gore gizli kategoriye mi gidiyor? (CV vb.)"""
    cfg = cfg or load_rules()
    settings = settings or load_settings()
    if str(path).startswith(str(expand(cfg["dest_root"]))):
        rel_cat = os.path.relpath(os.path.dirname(path), expand(cfg["dest_root"]))
        return is_private(rel_cat, settings)
    name = os.path.basename(path)
    ext = os.path.splitext(name)[1][1:].lower()
    cat = classify(cfg["rules"], name, ext, os.path.basename(os.path.dirname(path)))
    return bool(cat) and is_private(cat, settings)


def favs(c, n_notes=5, n_files=5):
    """Sabitlenenler + son notlar + son dosyalar (panelin bos hali)."""
    out = {"pins": [], "notes": [], "files": []}
    for p in load_pins():
        r = c.execute("SELECT path,name,is_dir,size,mtime FROM files WHERE path=?", (p,)).fetchone()
        if r:
            out["pins"].append(row_dict(r))
        elif os.path.exists(p):
            st = os.stat(p)
            out["pins"].append({"path": p, "name": os.path.basename(p), "is_dir": os.path.isdir(p),
                                "size": st.st_size, "mtime": st.st_mtime, "snippet": ""})
    pinned = set(load_pins())
    for r in c.execute("SELECT path,name,is_dir,size,mtime FROM files WHERE ext='note' ORDER BY mtime DESC LIMIT ?",
                       (n_notes + len(pinned),)):
        if r[0] not in pinned and len(out["notes"]) < n_notes:
            out["notes"].append(row_dict(r))
    # son dosyalar: Desktop/Downloads/Duzen'in ust seviyeleri (repo icleri degil)
    # gizlilik: kasaya gidecek (CV vb.) dosyalar ve kullanicinin 'burada gosterme' dedikleri hic listelenmez
    cfg, st = load_rules(), load_settings()
    hidden = set(st["privacy"].get("hidden_recent") or [])
    for r in c.execute("SELECT path,name,is_dir,size,mtime FROM files WHERE ext<>'note' AND is_dir=0 ORDER BY mtime DESC LIMIT 300"):
        rel = tilde(r[0])
        rs = str(ROOT_DIR)
        deep = r[0][len(rs):].count(os.sep) > 3 if r[0].startswith(rs + os.sep) else rel.count("/") > 2
        if r[0] in pinned or deep:
            continue
        if r[0] in hidden or private_path(r[0], cfg, st):
            continue
        out["files"].append(row_dict(r))
        if len(out["files"]) >= n_files:
            break
    return out


def cmd_favs(args):
    c = db()
    f = favs(c)
    if args.json:
        print(json.dumps(f, ensure_ascii=False))
        return
    flat, k = [], 1
    for title, key in (("★ Sabitlenenler", "pins"), ("📝 Son notlar", "notes"), ("📄 Son dosyalar", "files")):
        print(f"\n{title}")
        if not f[key]:
            print("   (bos — 'duzen pin N' ile ekle)" if key == "pins" else "   (yok)")
        print_results(f[key], k)
        flat += f[key]
        k += len(f[key])
    LAST_SEARCH.write_text(json.dumps(flat, ensure_ascii=False), encoding="utf-8")
    print("\nAcmak icin: duzen open N")


def record_open(path):
    c = db()
    c.execute("INSERT INTO opens(path,n,last) VALUES(?,1,?) ON CONFLICT(path) DO UPDATE SET n=n+1, last=excluded.last",
              (path, dt.datetime.now().timestamp()))
    c.commit()


def cmd_open(args):
    res = json.loads(LAST_SEARCH.read_text(encoding="utf-8")) if LAST_SEARCH.exists() else []
    if not (1 <= args.n <= len(res)):
        sys.exit("Gecersiz numara; once duzen search ...")
    path = res[args.n - 1]["path"]
    if path.startswith("notes:"):
        import notestore as NS
        NS.show(path[len("notes:"):])
    else:
        import host as H
        (H.reveal if args.reveal else H.open_path)(path)
    record_open(path)


# ---------------------------------------------------------------- arayuz

def cmd_ui(args):
    import urllib.request
    port = int(os.environ.get("DUZEN_PORT", "47821"))
    tok_file = DATA_DIR / "token"

    def ping():
        try:
            tok = tok_file.read_text().strip()
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/ping", headers={"X-Duzen-Token": tok})
            return urllib.request.urlopen(req, timeout=1).status == 200
        except Exception:
            return False

    if args.restart:
        import time as _t
        pat = str(APP_DIR / "server.py")
        subprocess.run(["/usr/bin/pkill", "-a", "-f", pat])  # -a: ust surecleri de dahil et (uygulama ici yeniden baslatma)
        for i in range(60):  # eski sunucu portu birakana kadar bekle; olmazsa zorla kapat
            if not ping():
                try:
                    import socket as _s
                    with _s.socket() as so:
                        so.setsockopt(_s.SOL_SOCKET, _s.SO_REUSEADDR, 1)
                        so.bind(("127.0.0.1", port))
                    break
                except OSError:
                    pass
            if i == 30:
                subprocess.run(["/usr/bin/pkill", "-9", "-a", "-f", pat])
            _t.sleep(0.2)
    if args.restart or not ping():
        log = open(DATA_DIR / "server.log", "a")
        subprocess.Popen([sys.executable, str(APP_DIR / "server.py")], stdout=log, stderr=log,
                         stdin=subprocess.DEVNULL, start_new_session=True, cwd=str(HOME))
        for _ in range(50):
            if ping():
                break
            import time
            time.sleep(0.1)
        else:
            sys.exit(f"Sunucu baslamadi; bkz. {DATA_DIR / 'server.log'}")
    url = f"http://127.0.0.1:{port}/?token={tok_file.read_text().strip()}"
    if args.no_open:
        print(f"Calisiyor: http://127.0.0.1:{port}")
        return
    app = next((a for a in (HOME / "Applications" / "Daypad.app", HOME / "Applications" / "Duzen.app") if a.exists()), HOME / "Applications" / "Daypad.app")
    chrome = "/Applications/Google Chrome.app"
    if app.exists() and not getattr(args, "chrome", False):
        subprocess.run(["open", "-a", str(app)])
    elif os.path.exists(chrome):
        subprocess.run(["open", "-na", chrome, "--args", f"--app={url}", "--window-size=1440,900"])
    else:
        subprocess.run(["open", url])
    print("Daypad acildi.")


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(prog="duzen", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("plan").set_defaults(fn=cmd_plan)
    a = sp.add_parser("apply"); a.add_argument("plan", nargs="?"); a.add_argument("-y", "--yes", action="store_true"); a.set_defaults(fn=cmd_apply)
    u = sp.add_parser("undo"); u.add_argument("batch", nargs="?"); u.set_defaults(fn=cmd_undo)
    sp.add_parser("history").set_defaults(fn=cmd_history)
    i = sp.add_parser("index"); i.add_argument("--no-ocr", action="store_true"); i.add_argument("--no-notes", action="store_true"); i.set_defaults(fn=cmd_index)
    nt = sp.add_parser("note", help="Apple Notes'a hizli not ekle"); nt.add_argument("text", nargs="*")
    nt.add_argument("-o", "--open", action="store_true"); nt.set_defaults(fn=cmd_note)
    pn = sp.add_parser("pin"); pn.add_argument("target"); pn.set_defaults(fn=cmd_pin)
    up = sp.add_parser("unpin"); up.add_argument("target"); up.set_defaults(fn=cmd_unpin)
    fv = sp.add_parser("favs"); fv.add_argument("--json", action="store_true"); fv.set_defaults(fn=cmd_favs)
    s = sp.add_parser("search"); s.add_argument("query", nargs="+"); s.add_argument("-n", type=int, default=15)
    s.add_argument("--json", action="store_true"); s.set_defaults(fn=cmd_search)
    o = sp.add_parser("open"); o.add_argument("n", type=int); o.add_argument("-r", "--reveal", action="store_true"); o.set_defaults(fn=cmd_open)
    ui = sp.add_parser("ui", help="Arayuzu ac"); ui.add_argument("--restart", action="store_true")
    ui.add_argument("--no-open", action="store_true"); ui.add_argument("--chrome", action="store_true", help="uygulama yerine Chrome penceresi"); ui.set_defaults(fn=cmd_ui)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
