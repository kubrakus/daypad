"""Eylem yapan asistan — doğal dili, GÜVENLİ bir eylem listesinden seçilmiş adımlara çevirir.

KURAL: Plan önce kullanıcıya gösterilir; kullanıcı "Yap" demeden hiçbir eylem çalışmaz.
Serbest kabuk komutu ÇALIŞTIRILMAZ: komutlar yalnızca terminale yapıştırılır (Enter'a kullanıcı basar).
"""
import json
import os
import re
import subprocess
from urllib.parse import quote, urlparse

import duzen as D
import launcher as L
import media as M
import host as H

VIEWS = {"home", "files", "notes", "mail", "organize", "vault", "integrations", "settings", "history"}
ACTIONS_DOC = """Kullanılabilir eylemler (başka eylem YOK):
- {"type":"open_app","name":"<uygulama adı>"}
- {"type":"open_url","url":"https://..."}
- {"type":"web_search","query":"..."}
- {"type":"media","cmd":"search|playpause|play|pause|next|previous","query":"<search için>"}   (Spotify/Müzik)
- {"type":"add_todo","text":"...","due":"YYYY-MM-DD ya da boş"}
- {"type":"add_note","text":"ilk satır başlık\\n..."}
- {"type":"open_view","view":"home|files|notes|mail|organize|vault|integrations|settings|history"}
- {"type":"open_folder","path":"~/... (yalnızca ev dizini altı)"}
- {"type":"terminal_paste","command":"..."}   (komut terminale YAPIŞTIRILIR, çalıştırılmaz)"""

SYS = ("Sen bir Mac çalışma alanı asistanının eylem planlayıcısısın. Kullanıcının Türkçe isteğini yalnızca aşağıdaki eylemlerle "
       "karşılanabilecek adımlara çevir. Eylemle yapılamayacak bir şeyse actions boş kalsın ve reply'da kısaca nedenini söyle. "
       "Asla parola, silme, para transferi, e-posta gönderme gibi eylem uydurma. Eylemler HENÜZ YAPILMADI: reply, kullanıcıya "
       "ne yapacağını soran kısa bir cümle olsun (ör. 'RCA'yı yarına ekleyip VS Code'u açayım mı?'). Cevabın YALNIZCA şu JSON olsun: "
       '{"reply":"kısa Türkçe açıklama","actions":[...]}\n' + ACTIONS_DOC)

_rx_media = re.compile(r"(spotify|muzi|sarki|music)", re.I)


def _orig(text, f, q):
    """Katlanmış metinde bulunan parçayı özgün (Türkçe harfli) metinden geri al."""
    fw, ow = f.split(), text.split()
    qw = q.split()
    if len(fw) == len(ow):
        for i in range(len(fw) - len(qw) + 1):
            if fw[i:i + len(qw)] == qw:
                return " ".join(ow[i:i + len(qw)])
    return q


def label(a):
    t = a.get("type")
    return {
        "open_app": lambda: f"“{a.get('name')}” uygulamasını aç",
        "open_url": lambda: f"Aç: {a.get('url')}",
        "web_search": lambda: f"Web'de ara: “{a.get('query')}”",
        "media": lambda: {"search": f"Spotify'da “{a.get('query')}” ara ve çalmayı dene", "playpause": "Müziği oynat/duraklat", "play": "Müziği oynat",
                          "pause": "Müziği duraklat", "next": "Sonraki şarkı", "previous": "Önceki şarkı"}.get(a.get("cmd"), "Müzik"),
        "add_todo": lambda: f"Yapılacaklara ekle: “{a.get('text')}”" + (f" ({a.get('due')})" if a.get("due") else ""),
        "add_note": lambda: f"Notlar'a ekle: “{(a.get('text') or '').splitlines()[0][:60]}”",
        "open_view": lambda: f"Daypad'de aç: {a.get('view')}",
        "open_folder": lambda: f"Klasörü aç: {a.get('path')}",
        "terminal_paste": lambda: f"Terminale yapıştır (çalıştırmadan): {a.get('command')}",
    }.get(t, lambda: "?")()


def _fast(text):
    """Sık istekler için yapay zekâsız hızlı yol."""
    f = D.fold(text)
    if _rx_media.search(f) or re.search(r"\b(cal|oynat|calsana|caliver)\b", f):
        if re.search(r"\b(durdur|duraklat|sustur|kapat)\b", f):
            return [{"type": "media", "cmd": "pause"}]
        if re.search(r"\b(sonraki|gec|atla|next)\b", f):
            return [{"type": "media", "cmd": "next"}]
        if re.search(r"\b(onceki|geri|previous)\b", f):
            return [{"type": "media", "cmd": "previous"}]
        m = re.search(r"(?:spotify['’]?(?:dan|den|da|de)?|muzik(?:ten)?|sarki)\s+(.+?)\s+(?:ac|cal|oynat|acar misin|calar misin|oynatir misin|ac lutfen|cal lutfen)\b", f) \
            or re.search(r"^(.+?)\s+(?:cal|oynat|calar misin|oynatir misin)\b", f)
        if m:
            q = m.group(1).strip(" '’")
            q = re.sub(r"^(spotify['’]?(dan|den|da|de)?|muzik)\s+", "", q)
            if q and q not in ("muzik", "sarki", "spotify"):
                return [{"type": "media", "cmd": "search", "query": _orig(text.lower(), f, q).strip(" '’")}]
        if re.search(r"\b(devam|oynat|cal|baslat)\b", f):
            return [{"type": "media", "cmd": "play"}]
    return None


def plan(text):
    acts = _fast(text)
    if acts:
        return {"reply": "Şunu yapayım mı?", "actions": [dict(a, label=label(a)) for a in acts]}
    import aitools as AT
    raw = AT._run(SYS, text[:2000], timeout=60)
    m = re.search(r"\{[\s\S]*\}", raw)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    acts = []
    for a in (data.get("actions") or [])[:6]:
        if isinstance(a, dict) and a.get("type") in {"open_app", "open_url", "web_search", "media", "add_todo", "add_note",
                                                       "open_view", "open_folder", "terminal_paste"}:
            acts.append(dict(a, label=label(a)))
    return {"reply": str(data.get("reply") or ("Şunu yapayım mı?" if acts else "Bunu yapabileceğim bir eylem bulamadım."))[:400],
            "actions": acts}


ALIAS = {"vscode": "visual studio code", "vs code": "visual studio code", "code": "visual studio code", "chrome": "google chrome",
         "iterm2": "iterm", "excel": "microsoft excel", "word": "microsoft word", "powerpoint": "microsoft powerpoint",
         "outlook": "microsoft outlook", "teams": "microsoft teams", "ayarlar": "system settings", "notlar": "notes", "takvim": "calendar"}


def _find_app(name):
    f = D.fold(name or "").strip()
    f = ALIAS.get(f, f)
    apps = L.installed_apps()
    exact = [a for a in apps if D.fold(a["name"]) == f]
    part = [a for a in apps if f and (f in D.fold(a["name"]) or f.replace(" ", "") in D.fold(a["name"]).replace(" ", ""))]
    return (exact or part or [None])[0]


def run(actions):
    """Kullanıcının ONAYLADIĞI eylemleri çalıştırır. Arayüzde yapılacaklar 'client' olarak geri döner."""
    results, client = [], []
    for a in (actions or [])[:6]:
        t = a.get("type")
        try:
            if t == "open_app":
                app = _find_app(a.get("name"))
                if not app:
                    raise ValueError(f"“{a.get('name')}” adında uygulama bulunamadı")
                H.open_app(app["path"])
                results.append({"ok": True, "label": f"{app['name']} açıldı"})
            elif t == "open_url":
                u = a.get("url", "")
                if urlparse(u).scheme not in ("http", "https"):
                    raise ValueError("yalnızca http/https adresleri")
                L.open_url(u)
                results.append({"ok": True, "label": "Adres açıldı"})
            elif t == "web_search":
                L.open_url("https://www.google.com/search?q=" + quote(a.get("query", "")))
                results.append({"ok": True, "label": "Arama açıldı"})
            elif t == "media":
                if not D.addon_on("music"):
                    raise ValueError("Müzik eklentisi kapalı (Ayarlar › Eklentiler)")
                r = M.cmd(a.get("cmd"), a.get("query", ""))
                results.append({"ok": True, "label": ("Spotify'da arandı" + (" ve çalınıyor" if r.get("played") else " — ilk şarkıya tıkla")) if a.get("cmd") == "search" else "Tamam"})
            elif t == "add_todo":
                import todos as TD
                TD.add(a.get("text", "")[:500], due=a.get("due") or None, source="asistan")
                results.append({"ok": True, "label": "Yapılacaklara eklendi"})
            elif t == "add_note":
                import notestore as NS
                nid = NS.add(a.get("text", "")[:20000])
                results.append({"ok": True, "label": "Notlar'a eklendi", "note": nid})
            elif t == "open_folder":
                p = os.path.realpath(D.expand(a.get("path", "~")))
                if not p.startswith(str(D.HOME)) or not os.path.isdir(p):
                    raise ValueError("klasör bulunamadı ya da ev dizini dışında")
                H.open_path(p)
                results.append({"ok": True, "label": "Klasör açıldı"})
            elif t in ("open_view", "terminal_paste"):
                if t == "open_view" and a.get("view") not in VIEWS:
                    raise ValueError("bilinmeyen ekran")
                client.append(a)
                results.append({"ok": True, "label": "Daypad'de"})
            else:
                raise ValueError("izin verilmeyen eylem")
        except Exception as e:
            results.append({"ok": False, "label": str(e)[:160]})
    return {"results": results, "client": client}
