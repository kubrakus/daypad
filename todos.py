"""Yapilacaklar listesi + sabah hatirlatmasi.

Kayit: ~/Library/Application Support/Daypad/todos.json  {items:[...], meta:{morning:"09:00", notify:true, last_notified:"YYYY-MM-DD", last_brief:"YYYY-MM-DD"}}
Sabah saati gelince (sunucu acikken) macOS bildirimi gonderilir; arayuz acilinca asistan gunun ozetini verir.
"""
import datetime as dt
import json
import subprocess
import threading
import time
import uuid

import duzen as D

FILE = D.DATA_DIR / "todos.json"
_lock = threading.Lock()


def _load():
    try:
        d = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("items", [])
    d.setdefault("meta", {})
    d["meta"].setdefault("morning", "09:00")
    d["meta"].setdefault("notify", True)
    return d


def _save(d):
    D.DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(FILE)


def get():
    with _lock:
        return _load()


def add(text, due=None, source="manual"):
    text = (text or "").strip()
    if not text:
        raise ValueError("bos gorev")
    if due and not _valid_date(due):
        raise ValueError("gecersiz tarih")
    with _lock:
        d = _load()
        it = {"id": uuid.uuid4().hex[:10], "text": text[:500], "done": False, "due": due or None,
              "created": time.time(), "source": source}
        d["items"].append(it)
        _save(d)
        return it


def update(item_id, **kw):
    with _lock:
        d = _load()
        it = next((x for x in d["items"] if x["id"] == item_id), None)
        if not it:
            raise FileNotFoundError("gorev yok")
        if "text" in kw and kw["text"].strip():
            it["text"] = kw["text"].strip()[:500]
        if "due" in kw:
            if kw["due"] and not _valid_date(kw["due"]):
                raise ValueError("gecersiz tarih")
            it["due"] = kw["due"] or None
        if "done" in kw:
            it["done"] = bool(kw["done"])
            it["doneAt"] = time.time() if it["done"] else None
        _save(d)
        return it


def remove(item_id):
    with _lock:
        d = _load()
        d["items"] = [x for x in d["items"] if x["id"] != item_id]
        _save(d)


def set_meta(**kw):
    with _lock:
        d = _load()
        if "morning" in kw:
            try:
                dt.datetime.strptime(kw["morning"], "%H:%M")
            except ValueError:
                raise ValueError("saat SS:DD olmali")
            d["meta"]["morning"] = kw["morning"]
        for k in ("notify", "last_brief"):
            if k in kw:
                d["meta"][k] = kw[k]
        _save(d)
        return d["meta"]


def _valid_date(s):
    try:
        dt.date.fromisoformat(s)
        return True
    except (TypeError, ValueError):
        return False


def summary(today=None):
    today = today or dt.date.today().isoformat()
    items = [x for x in get()["items"] if not x["done"]]
    overdue = [x for x in items if x.get("due") and x["due"] < today]
    due_today = [x for x in items if x.get("due") == today]
    nodate = [x for x in items if not x.get("due")]
    return {"open": len(items), "overdue": overdue, "today": due_today, "nodate": nodate}


NOTIFY_HOOK = None  # sunucu ayarlar: Daypad.app uzerinden (tiklayinca Daypad acilir)


def _notify(title, text):
    if NOTIFY_HOOK:
        return NOTIFY_HOOK(title, text, "home")
    import host as H
    H.notify(title, text, sound=True)


def morning_loop(extra=lambda: ""):
    """Sunucu acikken: her gun sabah saatinde bir kez macOS bildirimi."""
    while True:
        time.sleep(30)
        try:
            d = get()
            m = d["meta"]
            today = dt.date.today().isoformat()
            if not m.get("notify") or m.get("last_notified") == today:
                continue
            if dt.datetime.now().strftime("%H:%M") < m.get("morning", "09:00"):
                continue
            s = summary(today)
            parts = []
            if s["overdue"]:
                parts.append(f"{len(s['overdue'])} gecikmiş")
            if s["today"]:
                parts.append(f"{len(s['today'])} bugün")
            if s["nodate"]:
                parts.append(f"{len(s['nodate'])} tarihsiz")
            first = (s["overdue"] + s["today"] + s["nodate"])[:1]
            text = (" · ".join(parts) + " iş" if parts else "Listen boş ✨") + (f" — ilki: {first[0]['text'][:60]}" if first else "")
            ex = extra()
            _notify("Günaydın! Bugünün yapılacakları", text + (f"\n{ex}" if ex else ""))
            with _lock:
                d = _load()
                d["meta"]["last_notified"] = today
                _save(d)
        except Exception:
            pass
