"""Notion — kullanicinin kendi 'internal integration' token'i ile notlari arar, okur, yeni sayfa ekler.

Token: notion.so/my-integrations > New integration (yalnizca okuma + icerik ekleme yetkisi yeter).
Integration'i gormek istedigin sayfalara Notion'da "Connections > Daypad" ile eklersin; Daypad yalnizca onlari gorur.
Token Anahtar Zinciri / Kimlik Bilgisi Yoneticisi'nde durur, ayar dosyasina ve arayuze yazilmaz.
Silme = Notion'un cop kutusuna tasima (archived), geri alinabilir. Ek paket yok (urllib).
"""
import json
import time
import urllib.error
import urllib.request

import duzen as D
import host as H

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"
SECRET = ("Daypad Notion", "token")
CACHE = D.DATA_DIR / "notion-cache.json"


class NotionError(RuntimeError):
    pass


def token():
    return H.secret_get(*SECRET)


def set_token(t):
    t = (t or "").strip()
    if not t.startswith(("secret_", "ntn_")):
        raise NotionError("Bu bir Notion integration token'ı gibi görünmüyor (secret_… ya da ntn_… ile başlar)")
    H.secret_set(*SECRET, t, label="Daypad — Notion")
    try:
        me()
    except Exception:
        H.secret_delete(*SECRET)
        raise
    return {"ok": True}


def clear_token():
    H.secret_delete(*SECRET)
    return {"ok": True}


def _req(method, path, body=None, timeout=20):
    t = token()
    if not t:
        raise NotionError("Notion bağlı değil (Ayarlar › Notlar)")
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + t, "Notion-Version": VERSION, "Content-Type": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:  # hiz siniri: bekle, tekrar dene
                time.sleep(float(e.headers.get("Retry-After") or 1))
                continue
            try:
                msg = json.loads(e.read()).get("message", "")
            except Exception:
                msg = ""
            raise NotionError(f"Notion {e.code}: {msg or e.reason}"[:300])


def me():
    return _req("GET", "/users/me")


def _title(page):
    for v in (page.get("properties") or {}).values():
        if v.get("type") == "title":
            return "".join(t.get("plain_text", "") for t in v.get("title") or []).strip() or "Adsız sayfa"
    return "Adsız sayfa"


def pages(query="", limit=200):
    out, cursor = [], None
    while len(out) < limit:
        body = {"filter": {"property": "object", "value": "page"}, "page_size": 100,
                "sort": {"direction": "descending", "timestamp": "last_edited_time"}}
        if query:
            body["query"] = query
        if cursor:
            body["start_cursor"] = cursor
        r = _req("POST", "/search", body)
        for p in r.get("results") or []:
            if not p.get("archived") and not p.get("in_trash"):
                out.append({"id": p["id"], "title": _title(p), "edited": p.get("last_edited_time", ""), "url": p.get("url", ""),
                            "top": (p.get("parent") or {}).get("type") == "workspace"})
        if not r.get("has_more"):
            break
        cursor = r.get("next_cursor")
    return out[:limit]


def _rt(rich):
    return "".join(t.get("plain_text", "") for t in rich or [])


def _blocks_md(bid, depth=0):
    lines, cursor = [], None
    while True:
        r = _req("GET", f"/blocks/{bid}/children?page_size=100" + (f"&start_cursor={cursor}" if cursor else ""))
        for b in r.get("results") or []:
            t, d = b.get("type"), b.get(b.get("type"), {}) or {}
            txt, pad = _rt(d.get("rich_text")), "  " * depth
            if t in ("heading_1", "heading_2", "heading_3"):
                lines.append("#" * int(t[-1]) + " " + txt)
            elif t == "bulleted_list_item":
                lines.append(pad + "- " + txt)
            elif t == "numbered_list_item":
                lines.append(pad + "1. " + txt)
            elif t == "to_do":
                lines.append(pad + ("- [x] " if d.get("checked") else "- [ ] ") + txt)
            elif t == "code":
                lines += ["```" + (d.get("language") or ""), txt, "```"]
            elif t in ("quote", "callout"):
                lines.append("> " + txt)
            elif t == "divider":
                lines.append("---")
            elif t == "child_page":
                lines.append("📄 " + d.get("title", ""))
            elif txt or t == "paragraph":
                lines.append(pad + txt)
            if b.get("has_children") and depth < 2 and t not in ("child_page", "child_database"):
                lines += _blocks_md(b["id"], depth + 1)
        if not r.get("has_more"):
            return lines
        cursor = r.get("next_cursor")


def text(pid):
    return "\n".join(_blocks_md(pid)).strip()


def _md_blocks(md):
    """Markdown -> Notion bloklari (baslik, madde, yapilacak, alinti, kod, paragraf)."""
    out, code, buf = [], None, []

    def rt(s):
        return [{"type": "text", "text": {"content": s[i:i + 1900]}} for i in range(0, max(len(s), 1), 1900)] if s else []
    for ln in md.splitlines():
        if ln.startswith("```"):
            if code is None:
                code, buf = ln[3:].strip() or "plain text", []
            else:
                out.append({"type": "code", "code": {"rich_text": rt("\n".join(buf)), "language": code}})
                code = None
            continue
        if code is not None:
            buf.append(ln)
            continue
        s = ln.strip()
        if not s:
            continue
        if s.startswith("#"):
            n = min(len(s) - len(s.lstrip("#")), 3)
            out.append({"type": f"heading_{n}", f"heading_{n}": {"rich_text": rt(s.lstrip("#").strip())}})
        elif s.startswith(("- [ ] ", "- [x] ")):
            out.append({"type": "to_do", "to_do": {"rich_text": rt(s[6:]), "checked": s[3] == "x"}})
        elif s.startswith(("- ", "* ")):
            out.append({"type": "bulleted_list_item", "bulleted_list_item": {"rich_text": rt(s[2:])}})
        elif s[:1].isdigit() and ". " in s[:4]:
            out.append({"type": "numbered_list_item", "numbered_list_item": {"rich_text": rt(s.split(". ", 1)[1])}})
        elif s.startswith(">"):
            out.append({"type": "quote", "quote": {"rich_text": rt(s.lstrip("> "))}})
        elif s == "---":
            out.append({"type": "divider", "divider": {}})
        else:
            out.append({"type": "paragraph", "paragraph": {"rich_text": rt(s)}})
    if code is not None:
        out.append({"type": "code", "code": {"rich_text": rt("\n".join(buf)), "language": code}})
    return out


def create(parent, title, md):
    if not parent:
        raise NotionError("Yeni notların ekleneceği Notion sayfası seçilmedi (Ayarlar › Notlar)")
    blocks = _md_blocks(md)
    p = _req("POST", "/pages", {"parent": {"page_id": parent}, "properties": {"title": {"title": [{"text": {"content": title[:200]}}]}},
                                "children": blocks[:100]})
    for i in range(100, len(blocks), 100):
        _req("PATCH", f"/blocks/{p['id']}/children", {"children": blocks[i:i + 100]})
    return p["id"]


def archive(pid, on=True):
    return _req("PATCH", f"/pages/{pid}", {"archived": bool(on)})


def page(pid):
    return _req("GET", f"/pages/{pid}")


# ---- onbellek: arama/indeks icin metinler (yalnizca degisen sayfalar yeniden okunur)

def read_all(limit=200, per_sync=40):
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    ps, fresh, budget = pages(limit=limit), {}, per_sync
    for p in ps:
        c = cache.get(p["id"])
        if c and c.get("edited") == p["edited"]:
            fresh[p["id"]] = c
            continue
        txt, got = (c.get("text", "") if c else ""), False
        if budget > 0:
            budget -= 1
            try:
                txt, got = text(p["id"]), True
            except NotionError:
                pass
        # okunamadiysa 'edited' bos kalir: bir sonraki eslemede yeniden denenir
        fresh[p["id"]] = {"edited": p["edited"] if got else "", "title": p["title"], "text": txt, "url": p["url"]}
    CACHE.write_text(json.dumps(fresh, ensure_ascii=False), encoding="utf-8")
    return ps, fresh
