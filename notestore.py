"""Not deposu — macOS'ta Apple Notlar, diger platformlarda Daypad'in kendi notlari.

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
import datetime as dt
import html
import json
import os
import re
import secrets
import sys

import duzen as D

APPLE = sys.platform == "darwin"
KIND = "apple" if APPLE else "daypad"


# ---------------------------------------------------------------- Daypad notlari (dosya tabanli)

def _dir():
    d = D.ROOT_DIR / "Notlar"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _trash_dir():
    d = _dir() / ".cop"
    d.mkdir(parents=True, exist_ok=True)
    return d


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


def read_all():
    return json.loads(D.osa_js(D.NOTES_READ_JS)) if APPLE else _local_read_all()


def body(nid):
    return json.loads(D.osa_js(NOTE_BODY_JS, nid)) if APPLE else _local_body(nid)


def text(nid):
    return json.loads(D.osa_js(NOTE_TEXT_JS, nid)) if APPLE else _local_text(nid)


def add(text_, markdown=False):
    if not APPLE:
        return _local_add(text_, markdown)
    if markdown:
        import aitools as AT
        return D.osa_js(NOTES_ADD_HTML_JS, AT.md2html(text_))
    return D.osa_js(D.NOTES_ADD_JS, text_)


def delete(nid):
    return json.loads(D.osa_js(NOTE_DELETE_JS, nid)) if APPLE else _local_delete(nid)


def trash():
    return json.loads(D.osa_js(NOTES_TRASH_JS)) if APPLE else _local_trash()


def restore(nid, account=None, folder=None):
    if APPLE:
        return json.loads(D.osa_js(NOTE_RESTORE_JS, nid, account or "iCloud", folder or "Notes"))
    return _local_restore(nid, account, folder)


def show(nid):
    return D.osa_js(D.NOTES_SHOW_JS, nid) if APPLE else _local_show(nid)
