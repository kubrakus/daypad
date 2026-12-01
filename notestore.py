"""Not deposu — kullanicinin sectigi not araci (Ayarlar › Notlar / kurulum sihirbazi):
    daypad  : Daypad'in kendi notlari (~/Daypad/Notlar/*.md) — Mac disinda varsayilan
    apple   : Apple Notlar (yalnizca Mac) — Mac'te varsayilan
    folder  : herhangi bir Markdown/metin klasoru (Obsidian, Logseq, Typora, Joplin disa aktarimi ...);
              not secilen duzenleyicide acilir (Notepad++, VS Code, Obsidian ...)
    notion  : Notion (kullanicinin integration token'i)
    onenote : OneNote masaustu (yalnizca Windows)

Daypad notlari: ~/Daypad/Notlar/<id>.md  (duz Markdown; ilk satir baslik). Daypad olmadan da okunur/tasinir.
Silinen not kaybolmaz: Notlar/.cop/ klasorune tasinir, oradan geri alinir (otomatik kalici silme yok).

Ortak arayuz (Apple Notlar ile ayni bicimler):
    read_all()                -> {"ids","names","md","pt"}   (md: ISO tarih, pt: duz metin)
    body(id)                  -> {"name","body"(HTML),"md"}
    text(id)                  -> {"name","text"}
    add(text, markdown=False) -> id
    delete(id)                -> {"ok","account","folder","name"} | {"error":...}
    trash()                   -> [{"id","name","md","account"}]
    restore(id, account, folder) -> {"ok","folder"} | {"error":...}
    show(id)                  -> notu uygulamasinda ac
"""
import base64
import datetime as dt
import html
import json
import os
import re
import secrets
import sys
from pathlib import Path

import duzen as D

APPLE = sys.platform == "darwin"
PROVIDERS = ("daypad", "apple", "folder", "notion", "onenote")


def conf():
    return D.load_settings().get("notes") or {}


def kind():
    p = conf().get("provider") or ("apple" if APPLE else "daypad")
    if (p == "apple" and not APPLE) or (p == "onenote" and os.name != "nt") or p not in PROVIDERS:
        return "daypad"
    if p == "folder" and not conf().get("folder"):
        return "daypad"
    return p


KIND = kind()  # eski kod icin; guncel deger icin kind()


# ---------------------------------------------------------------- Daypad notlari (dosya tabanli)

def _dir():
    if kind() == "folder":
        return Path(conf()["folder"])
    d = D.ROOT_DIR / "Notlar"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _trash_dir():
    d = _dir() / (".trash" if kind() == "folder" else ".cop")  # Obsidian da .trash kullanir
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---- secilen klasor: alt klasorler dahil .md/.txt; kimlik = goreli yolun base64'u (f-...)
NOTE_EXT = (".md", ".markdown", ".txt")


def _fid(rel):
    return "f-" + base64.urlsafe_b64encode(rel.encode("utf-8")).decode().rstrip("=")


def _fpath(nid):
    if not (nid or "").startswith("f-"):
        raise ValueError("gecersiz not kimligi")
    raw = nid[2:]
    rel = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8")
    root = _dir().resolve()
    f = (root / rel).resolve()
    if root not in f.parents:
        raise PermissionError("not klasoru disi")
    return f


def _folder_files():
    root = _dir()
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if not d.startswith(".") and d not in ("node_modules",)]
        for fn in fns:
            if fn.lower().endswith(NOTE_EXT) and not fn.startswith("."):
                yield Path(dp) / fn


def _folder_read_all(limit=3000):
    root = _dir()
    fs = sorted(_folder_files(), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
    ids, names, md, pt = [], [], [], []
    for f in fs:
        t = f.read_text(encoding="utf-8", errors="replace")[:200000]
        ids.append(_fid(f.relative_to(root).as_posix()))
        names.append(_title(t) if f.suffix.lower() != ".txt" else (f.stem or _title(t)))
        md.append(_iso(f.stat().st_mtime))
        pt.append(t)
    return {"ids": ids, "names": names, "md": md, "pt": pt}


def _safe_name(title):
    n = re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title)).strip(" .")[:80] or "Not"
    return n


def _folder_add(text, markdown=False):
    t = text if markdown else text.strip()
    name = _safe_name(_title(t))
    f = _dir() / f"{name}.md"
    i = 2
    while f.exists():  # asla ustune yazma
        f = _dir() / f"{name} ({i}).md"
        i += 1
    f.write_text(t.rstrip() + "\n", encoding="utf-8")
    return _fid(f.relative_to(_dir()).as_posix())


def _folder_delete(nid):
    f = _fpath(nid)
    if not f.exists():
        return {"error": "not bulunamadi"}
    rel = f.relative_to(_dir().resolve()).as_posix()
    dst = _trash_dir() / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst = dst.with_name(f"{dst.stem}-{secrets.token_hex(2)}{dst.suffix}")
    os.replace(f, dst)  # silinmez: .trash klasorune tasinir
    return {"ok": True, "account": "Klasör", "folder": str(Path(rel).parent) if "/" in rel else "", "name": _title(dst.read_text(encoding="utf-8", errors="replace"))}


def _folder_trash():
    t, out = _trash_dir(), []
    for f in sorted((x for x in t.rglob("*") if x.is_file() and x.suffix.lower() in NOTE_EXT), key=lambda p: p.stat().st_mtime, reverse=True):
        out.append({"id": "t-" + base64.urlsafe_b64encode(f.relative_to(t).as_posix().encode()).decode().rstrip("="),
                    "name": _title(f.read_text(encoding="utf-8", errors="replace")), "md": _iso(f.stat().st_mtime), "account": "Klasör"})
    return out


def _folder_restore(nid):
    raw = nid[2:]
    rel = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8")
    t = _trash_dir().resolve()
    src = (t / rel).resolve()
    if t not in src.parents or not src.exists():
        return {"error": "çöp kutusunda yok"}
    dst = _dir() / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst = dst.with_name(f"{dst.stem}-{secrets.token_hex(2)}{dst.suffix}")
    os.replace(src, dst)
    return {"ok": True, "folder": str(Path(rel).parent)}


def _open_editor(path):
    """Notu kullanicinin sectigi duzenleyicide ac (yoksa sistemin varsayilani)."""
    import host
    ed = conf().get("editor") or ""
    if not ed:
        return host.open_path(path)
    if ed == "obsidian":
        import urllib.parse
        return host.open_url("obsidian://open?path=" + urllib.parse.quote(str(path)))
    if sys.platform == "darwin":
        import subprocess
        subprocess.Popen(["open", "-a", ed, str(path)])
    elif os.name == "nt":
        import subprocess
        subprocess.Popen([ed, str(path)], creationflags=0x08000000)
    else:
        import subprocess
        subprocess.Popen([ed, str(path)], start_new_session=True)


EDITORS = [  # (gorunen ad, kurulu uygulama adinda aranacak, deger)
    ("Notepad++", "notepad++", None), ("Visual Studio Code", "visual studio code", None), ("Obsidian", "obsidian", "obsidian"),
    ("Typora", "typora", None), ("Sublime Text", "sublime text", None), ("Zed", "zed", None), ("MarkText", "marktext", None),
    ("Logseq", "logseq", None), ("Joplin", "joplin", None), ("TextEdit", "textedit", None), ("Notepad", "notepad", None),
]


def editors():
    """Bilgisayarda bulunan duzenleyiciler: [{"name","value"}] (value = uygulama yolu ya da 'obsidian')."""
    import host
    try:
        apps = host.installed_apps()
    except Exception:
        apps = []
    out = []
    for label, key, val in EDITORS:
        a = next((x for x in apps if x.get("name", "").lower() == key or x.get("name", "").lower().startswith(key + " ")), None)
        if a and not any(o["name"] == label for o in out):
            out.append({"name": label, "value": val or a.get("path") or label})
    if os.name == "nt" and not any(o["name"] == "Notepad" for o in out):
        out.append({"name": "Notepad", "value": "notepad.exe"})
    return out


# ---- Notion / OneNote: Daypad'in sildikleri (geri alma listesi)
def _gone_file(k):
    return D.DATA_DIR / f"notes-trash-{k}.json"


def _gone(k):
    try:
        return json.loads(_gone_file(k).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _gone_save(k, items):
    _gone_file(k).write_text(json.dumps(items[:200], ensure_ascii=False), encoding="utf-8")


def _safe_id(nid):
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", nid or ""):
        raise ValueError("gecersiz not kimligi")
    return nid


def _iso(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _title(text):
    first = next((ln for ln in (text or "").splitlines() if ln.strip()), "Adsız not")
    return re.sub(r"^#+\s*", "", first).strip()[:160] or "Adsız not"


def _local_read_all():
    ids, names, md, pt = [], [], [], []
    for f in sorted(_dir().glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
        t = f.read_text(encoding="utf-8", errors="replace")
        ids.append(f.stem)
        names.append(_title(t))
        md.append(_iso(f.stat().st_mtime))
        pt.append(t)
    return {"ids": ids, "names": names, "md": md, "pt": pt}


def _md_html(text):
    try:
        import aitools as AT
        return AT.md2html(text)
    except Exception:
        return "".join(f"<div>{html.escape(ln) or '<br>'}</div>" for ln in text.splitlines())


def _local_body(nid):
    f = _dir() / f"{_safe_id(nid)}.md"
    t = f.read_text(encoding="utf-8", errors="replace")
    return {"name": _title(t), "body": _md_html(t), "md": _iso(f.stat().st_mtime)}


def _local_text(nid):
    t = (_dir() / f"{_safe_id(nid)}.md").read_text(encoding="utf-8", errors="replace")
    return {"name": _title(t), "text": t}


def _local_add(text, markdown=False):
    nid = dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3)
    body = text if markdown else ("# " + text.strip() if text.strip() and "\n" not in text.strip() else text)
    (_dir() / f"{nid}.md").write_text(body.rstrip() + "\n", encoding="utf-8")
    return nid


def _local_delete(nid):
    f = _dir() / f"{_safe_id(nid)}.md"
    if not f.exists():
        return {"error": "not bulunamadi"}
    name = _title(f.read_text(encoding="utf-8", errors="replace"))
    os.replace(f, _trash_dir() / f.name)  # silinmez, cop klasorune tasinir
    return {"ok": True, "account": "Daypad", "folder": "Notlar", "name": name}


def _local_trash():
    out = []
    for f in sorted(_trash_dir().glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True):
        out.append({"id": f.stem, "name": _title(f.read_text(encoding="utf-8", errors="replace")),
                    "md": _iso(f.stat().st_mtime), "account": "Daypad"})
    return out


def _local_restore(nid, account=None, folder=None):
    src = _trash_dir() / f"{_safe_id(nid)}.md"
    if not src.exists():
        return {"error": "çöp kutusunda yok"}
    dst = _dir() / src.name
    if dst.exists():  # ayni adla not varsa ustune yazma
        dst = _dir() / f"{nid}-{secrets.token_hex(2)}.md"
    os.replace(src, dst)
    return {"ok": True, "folder": "Notlar"}


def _local_show(nid):
    import host
    host.open_path(_dir() / f"{_safe_id(nid)}.md")


# ---------------------------------------------------------------- Apple Notlar (mevcut betikler)

NOTE_BODY_JS = r'''
function run(argv) { const n = Application("Notes").notes.byId(argv[0]);
  return JSON.stringify({name: n.name(), body: n.body(), md: n.modificationDate().toISOString()}); }
'''
NOTE_TEXT_JS = r'''
function run(argv) { const n = Application("Notes").notes.byId(argv[0]); return JSON.stringify({name: n.name(), text: n.plaintext()}); }
'''
NOTES_ADD_HTML_JS = r'''
function run(argv) { const N = Application("Notes"); const note = N.Note({body: argv[0]});
  N.defaultAccount().defaultFolder().notes.push(note); return note.id(); }
'''
NOTE_DELETE_JS = r'''
function run(argv) { const N = Application("Notes"); const n = N.notes.byId(argv[0]);
  let acc = null, folder = "Notes";
  try { folder = n.container().name(); } catch (e) {}
  N.accounts().forEach(a => { try { if (a.notes.id().indexOf(argv[0]) >= 0) acc = a; } catch (e) {} });
  if (!acc) return JSON.stringify({error: "not bulunamadi"});
  let hasTrash = false; try { acc.folders.byName("Recently Deleted").name(); hasTrash = true; } catch (e) {}
  if (!hasTrash) return JSON.stringify({error: "notrash", account: acc.name()});
  const name = n.name(); N.delete(n);
  return JSON.stringify({ok: true, account: acc.name(), folder: folder, name: name}); }
'''
NOTE_RESTORE_JS = r'''
function run(argv) { const N = Application("Notes"); const acc = N.accounts.byName(argv[1] || "iCloud");
  const rd = acc.folders.byName("Recently Deleted").notes; if (rd.id().indexOf(argv[0]) < 0) return JSON.stringify({error: "çöp kutusunda yok"});
  let to; try { to = acc.folders.byName(argv[2] || "Notes"); to.name(); } catch (e) { to = acc.folders.byName("Notes"); }
  N.move(rd.byId(argv[0]), {to: to}); return JSON.stringify({ok: true, folder: to.name()}); }
'''
NOTES_TRASH_JS = r'''
const N = Application("Notes"); const out = [];
N.accounts().forEach(a => { try { const f = a.folders.byName("Recently Deleted").notes; const ids = f.id(), nm = f.name(), md = f.modificationDate();
  ids.forEach((id, i) => out.push({id: id, name: nm[i], md: md[i].toISOString(), account: a.name()})); } catch (e) {} });
JSON.stringify(out);
'''


def _nid(k, raw):
    return k + "-" + base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _raw(nid):
    r = nid[2:]
    return base64.urlsafe_b64decode(r + "=" * (-len(r) % 4)).decode()


def read_all():
    k = kind()
    if k == "apple":
        return json.loads(D.osa_js(D.NOTES_READ_JS))
    if k == "folder":
        return _folder_read_all()
    if k == "notion":
        import notion as NO
        ps, cache = NO.read_all()
        return {"ids": [_nid("n", p["id"]) for p in ps], "names": [p["title"] for p in ps],
                "md": [p["edited"] for p in ps], "pt": [(cache.get(p["id"]) or {}).get("text", "") for p in ps]}
    if k == "onenote":
        import onenote as ON
        pg = ON.hierarchy()
        return {"ids": [_nid("o", x["id"]) for x in pg], "names": [x["name"] for x in pg],
                "md": [x["md"] or _iso(0) for x in pg], "pt": [x["name"] + " · " + x["section"] for x in pg]}
    return _local_read_all()


def text(nid):
    k = kind()
    if k == "apple":
        return json.loads(D.osa_js(NOTE_TEXT_JS, nid))
    if k == "folder":
        t = _fpath(nid).read_text(encoding="utf-8", errors="replace")
        return {"name": _title(t), "text": t}
    if k == "notion":
        import notion as NO
        pid = _raw(nid)
        return {"name": NO._title(NO.page(pid)), "text": NO.text(pid)}
    if k == "onenote":
        import onenote as ON
        name, t = ON.page_text(_raw(nid))
        return {"name": name, "text": t}
    return _local_text(nid)


def body(nid):
    k = kind()
    if k == "apple":
        return json.loads(D.osa_js(NOTE_BODY_JS, nid))
    if k == "daypad":
        return _local_body(nid)
    t = text(nid)
    md = _iso(_fpath(nid).stat().st_mtime) if k == "folder" else ""
    return {"name": t["name"], "body": _md_html(t["text"]), "md": md}


def add(text_, markdown=False):
    k = kind()
    if k == "folder":
        return _folder_add(text_, markdown)
    if k == "notion":
        import notion as NO
        return _nid("n", NO.create(conf().get("notion_parent"), _title(text_), text_))
    if k == "onenote":
        import onenote as ON
        lines = text_.strip().splitlines()
        return _nid("o", ON.create(conf().get("onenote_section"), _title(text_), "\n".join(lines[1:]) if len(lines) > 1 else ""))
    if k != "apple":
        return _local_add(text_, markdown)
    if markdown:
        import aitools as AT
        return D.osa_js(NOTES_ADD_HTML_JS, AT.md2html(text_))
    return D.osa_js(D.NOTES_ADD_JS, text_)


def delete(nid):
    k = kind()
    if k == "apple":
        return json.loads(D.osa_js(NOTE_DELETE_JS, nid))
    if k == "folder":
        return _folder_delete(nid)
    if k in ("notion", "onenote"):
        name = text(nid)["name"] if k == "notion" else nid
        if k == "notion":
            import notion as NO
            NO.archive(_raw(nid), True)  # Notion cop kutusu: geri alinabilir
        else:
            import onenote as ON
            name = next((x["name"] for x in ON.hierarchy() if x["id"] == _raw(nid)), "Sayfa")
            ON.delete(_raw(nid))  # OneNote geri donusum kutusu
        g = _gone(k)
        g.insert(0, {"id": nid, "name": name, "md": _iso(__import__("time").time()), "account": k.capitalize()})
        _gone_save(k, g)
        return {"ok": True, "account": "Notion" if k == "notion" else "OneNote", "folder": "", "name": name}
    return _local_delete(nid)


def trash():
    k = kind()
    if k == "apple":
        return json.loads(D.osa_js(NOTES_TRASH_JS))
    if k == "folder":
        return _folder_trash()
    if k in ("notion", "onenote"):
        return _gone(k)
    return _local_trash()


def restore(nid, account=None, folder=None):
    k = kind()
    if k == "apple":
        return json.loads(D.osa_js(NOTE_RESTORE_JS, nid, account or "iCloud", folder or "Notes"))
    if k == "folder":
        return _folder_restore(nid)
    if k == "notion":
        import notion as NO
        NO.archive(_raw(nid), False)
        _gone_save(k, [x for x in _gone(k) if x["id"] != nid])
        return {"ok": True, "folder": "Notion"}
    if k == "onenote":
        return {"error": "OneNote'ta: Defter › Geri Dönüşüm Kutusu'ndan geri alabilirsin (60 gün tutulur)."}
    return _local_restore(nid, account, folder)


def show(nid):
    k = kind()
    if k == "apple":
        return D.osa_js(D.NOTES_SHOW_JS, nid)
    if k == "folder":
        return _open_editor(_fpath(nid))
    if k == "notion":
        import host
        import notion as NO
        url = NO.page(_raw(nid)).get("url") or ""
        return host.open_url(url.replace("https://www.notion.so/", "notion://www.notion.so/") if conf().get("notion_app") else url)
    if k == "onenote":
        import onenote as ON
        return ON.show(_raw(nid))
    return _local_show(nid)
