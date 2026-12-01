"""Düzenleme önerileri ve izleme.

- suggest(): kuralı olmayan dosyalar için (1) var olan klasörlere, (2) ortak ada sahip dosyalar için yeni klasörlere öneri.
  Yalnızca dosya ADLARINA bakar; içerik okumaz. Hiçbir şey taşımaz.
- accept(): kullanıcının ONAYLADIĞI önerileri kalıcı kural olarak rules.json'a ekler (taşıma yine ayrı onayla).
- ai_suggest(): kullanıcı açıkça isterse dosya adlarını (içerik değil) yapay zekâya gönderip öneri alır.
"""
import json
import os
import re
import time
import uuid
from pathlib import Path

import duzen as D

STOP = set("""ve ile the and for from with final son yeni new copy kopya kopyasi image img scan document doc dosya file
untitled adsiz belge rapor report version versiyon draft taslak tr en pdf docx xlsx pptx jpeg jpg png zip""".split())
DOCS = {"pdf", "doc", "docx", "xls", "xlsx", "csv", "ppt", "pptx", "key", "pages", "numbers", "md", "txt", "rtf", "odt"}
IMGS = {"jpg", "jpeg", "png", "heic", "gif", "webp", "tiff", "bmp", "svg", "mov", "mp4"}
ARCH = {"zip", "rar", "7z", "tar", "gz", "tgz", "dmg"}


def _tokens(name):
    stem = os.path.splitext(name)[0]
    return [t for t in re.split(r"[^0-9a-z]+", D.fold(D.nfc(stem))) if len(t) >= 3 and not t.isdigit() and t not in STOP]


def _folders(root, depth=3):
    out = []
    root = Path(root)
    if not root.exists():
        return out
    for dp, dns, _ in os.walk(root):
        rel = os.path.relpath(dp, root)
        lvl = 0 if rel == "." else rel.count(os.sep) + 1
        dns[:] = [d for d in dns if not d.startswith(".") and not d.endswith(".sparsebundle")]
        if lvl >= depth:
            dns[:] = []
        if rel != ".":
            out.append((rel, set(t for seg in rel.split(os.sep) for t in _tokens(seg))))
    return out


def _parent_for(exts, existing_tops):
    if exts <= IMGS:
        return "Medya"
    if exts <= ARCH:
        return "Arsiv"
    if exts <= DOCS:
        return "Is" if "Is" in existing_tops else "Belgeler"
    return "Diger"


def _title(tok):
    return tok[:1].upper() + tok[1:]


def _stem(t):
    return t[:5] if len(t) >= 6 else t


def _folder_index(root, depth=4, max_files=400):
    """Her klasör için: klasör adındaki kökler + içindeki dosya adlarının kökleri + uzantılar."""
    import math
    from collections import Counter
    idx = {}
    root = Path(root)
    if not root.exists():
        return idx, {}
    for dp, dns, fns in os.walk(root):
        rel = os.path.relpath(dp, root)
        lvl = 0 if rel == "." else rel.count(os.sep) + 1
        dns[:] = [d for d in dns if not d.startswith(".") and not d.endswith(".sparsebundle")]
        if lvl >= depth:
            dns[:] = []
        if rel == ".":
            continue
        seg = Counter(_stem(t) for part in rel.split(os.sep) for t in _tokens(part))
        files = Counter()
        exts = Counter()
        for f in fns[:max_files]:
            if f.startswith("."):
                continue
            files.update(set(_stem(t) for t in _tokens(f)))
            exts[os.path.splitext(f)[1][1:].lower()] += 1
        idx[rel] = {"seg": seg, "files": files, "exts": exts, "n": max(1, sum(exts.values()))}
    df = Counter()
    for v in idx.values():
        df.update(set(v["seg"]) | set(v["files"]))
    N = max(1, len(idx))
    idf = {t: math.log(1 + N / c) for t, c in df.items()}
    return idx, idf


def _best_folder(name, idx, idf):
    toks = {_stem(t) for t in _tokens(name)}
    ext = os.path.splitext(name)[1][1:].lower()
    best, bs, why = None, 0.0, []
    for rel, v in idx.items():
        sc, hits = 0.0, []
        for t in toks:
            w = idf.get(t, 0)
            if t in v["seg"]:
                sc += 2.5 * w; hits.append(t)
            elif v["files"].get(t, 0) >= 1:
                sc += w * min(v["files"][t], 3) / 1.5; hits.append(t)
        if not hits:
            continue
        sc += 0.8 * v["exts"].get(ext, 0) / v["n"]   # ayni turde dosyalar zaten orada mi
        sc += 0.05 * rel.count(os.sep)               # daha ozel (derin) klasor
        if sc > bs:
            best, bs, why = rel, sc, hits
    return (best, bs, why) if bs >= 1.2 else (None, 0, [])


def suggest(plan):
    root = Path(plan.get("dest_root") or D.ROOT_DIR)
    unm = [i for i in plan["items"] if i["kind"] == "unmatched" and not i.get("is_dir")]
    recent = [i for i in plan["items"] if i.get("recent") and not i.get("is_dir")]
    targets = unm + [i for i in recent if not i.get("predict")]
    idx, idf = _folder_index(root)
    tops = {f.split(os.sep)[0] for f in idx}
    projects = []
    try:
        projects = [(n, set(_tokens(n))) for n in os.listdir(D.expand("~/Desktop"))
                    if os.path.isdir(os.path.join(D.expand("~/Desktop"), n)) and not n.startswith(".")]
    except OSError:
        pass
    sugg, used, groups = [], set(), {}
    # 1) var olan klasöre uyanlar (klasör adları + içlerindeki dosya adları)
    for it in targets:
        rel, sc, hits = _best_folder(it["name"], idx, idf)
        if rel:
            g = groups.setdefault(rel, {"files": [], "hits": set()})
            g["files"].append(it)
            g["hits"].update(hits)
            used.add(it["src"])
    for rel, g in groups.items():
        tok = sorted(g["hits"], key=lambda t: (-idf.get(t, 0), -len(t)))[0]
        sugg.append({"id": uuid.uuid4().hex[:8], "kind": "existing", "folder": rel.replace(os.sep, "/"),
                     "files": [{"src": f["src"], "name": f["name"], "recent": bool(f.get("recent"))} for f in g["files"]],
                     "rule": {"to": rel.replace(os.sep, "/"), "name": [re.escape(tok)]},
                     "reason": f"adında “{tok}…” geçiyor; ~/{root.name}/{rel} içinde benzer adlı dosyalar var"})
    # 2) ortak sözcük ya da Masaüstü projesi -> yeni klasör
    rest = [i for i in targets if i["src"] not in used]
    tokmap = {}
    for it in rest:
        for t in {_stem(t) for t in _tokens(it["name"])}:
            tokmap.setdefault(t, []).append(it)
    for tok, fs in sorted(tokmap.items(), key=lambda kv: (-len(kv[1]), -len(kv[0]))):
        fs = [f for f in fs if f["src"] not in used]
        proj = next((n for n, pt in projects if any(_stem(x) == tok for x in pt) and len(tok) >= 4), None)
        if len(fs) < 2 and not (fs and proj):
            continue
        exts = {os.path.splitext(f["name"])[1][1:].lower() for f in fs}
        folder = f"{_parent_for(exts, tops)}/{_title(proj.split('-')[0] if proj else tok)}"
        sugg.append({"id": uuid.uuid4().hex[:8], "kind": "new", "folder": folder,
                     "files": [{"src": f["src"], "name": f["name"], "recent": bool(f.get("recent"))} for f in fs],
                     "rule": {"to": folder, "name": [re.escape(tok)]},
                     "reason": (f"Masaüstündeki “{proj}” projesiyle ilgili görünüyor" if proj else f"{len(fs)} dosyanın adında “{tok}…” ortak")})
        used.update(f["src"] for f in fs)
    left = [{"src": i["src"], "name": i["name"], "recent": bool(i.get("recent"))} for i in targets if i["src"] not in used]
    rec = [{"src": i["src"], "name": i["name"], "predict": i.get("predict"), "private": bool(i.get("predict_private"))}
           for i in recent]
    return {"suggestions": sugg, "unmatched_left": left, "recent": rec, "root": str(root)}


def _safe_folder(folder):
    folder = (folder or "").strip().strip("/")
    if not folder or ".." in folder.split("/") or folder.startswith("~") or len(folder) > 120:
        raise ValueError("geçersiz klasör")
    return re.sub(r"[^\w\-./ çğıöşüÇĞİÖŞÜ]", "", folder)


def accept(items):
    """Onaylanan önerileri kurala çevirir (rules.json'ın başına). Dosyaları TAŞIMAZ."""
    cfg = D.load_rules()
    added = []
    for s in items or []:
        folder = _safe_folder(s.get("folder"))
        if s.get("once"):  # yalnizca bu dosyalar (tam ad eslesmesi)
            pats = ["^" + re.escape(D.fold(D.nfc(f.get("name", "")))) + "$" for f in s.get("files", []) if f.get("name")]
        else:
            pats = [p for p in (s.get("rule") or {}).get("name", []) if isinstance(p, str) and 0 < len(p) < 120]
        if not pats:
            continue
        for p in pats:
            re.compile(p)
        rule = {"to": folder, "name": pats, "_src": "daypad-oneri", "_t": time.strftime("%Y-%m-%d")}
        if any(r.get("to") == folder and r.get("name") == pats for r in cfg["rules"]):
            continue
        cfg["rules"].insert(0, rule)
        added.append(rule)
    if added:
        tmp = D.USER_RULES.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(D.USER_RULES)
    return {"added": len(added), "rules": added}


AI_SYS = ("You organize files into folders. You get ONLY file names (no contents) that matched no rule, and the list of "
          "existing folders. Suggest where each file should go: prefer an existing folder; propose a NEW folder only when "
          "2+ files share a clear topic or a file clearly belongs to a project. Folder paths are relative, max 2 levels, "
          "ASCII letters, digits, '-' (Turkish words without diacritics are fine, e.g. 'Is/Hopper'). For each group also give "
          "a short lowercase regex that matches the folded file name (Turkish letters folded to ascii) for future files. "
          "Return ONLY JSON: {\"groups\":[{\"folder\":\"...\",\"files\":[\"exact file name\"],\"regex\":\"...\",\"why\":\"short Turkish reason\"}]}. "
          "Leave out files you are unsure about.")


def ai_suggest(plan):
    import aitools as AT
    items = [i for i in plan["items"] if (i["kind"] == "unmatched" or (i.get("recent") and not i.get("predict"))) and not i.get("is_dir")]
    if not items:
        return {"suggestions": []}
    root = Path(plan.get("dest_root") or D.ROOT_DIR)
    folders = [f.replace(os.sep, "/") for f, _ in _folders(root, 2)]
    prompt = json.dumps({"files": [i["name"] for i in items][:80], "existing_folders": folders[:200]}, ensure_ascii=False)
    raw = AT._run(AI_SYS, prompt, timeout=120)
    m = re.search(r"\{[\s\S]*\}", raw)
    data = json.loads(m.group(0)) if m else {"groups": []}
    by = {i["name"]: i for i in items}
    out = []
    for g in data.get("groups", [])[:20]:
        try:
            folder = _safe_folder(g.get("folder"))
            rx = str(g.get("regex") or "")[:100]
            re.compile(rx)
        except Exception:
            continue
        fs = [by[n] for n in g.get("files", []) if n in by]
        if not fs or not rx:
            continue
        out.append({"id": uuid.uuid4().hex[:8], "kind": "existing" if folder in folders else "new", "folder": folder,
                    "files": [{"src": f["src"], "name": f["name"]} for f in fs], "rule": {"to": folder, "name": [rx]},
                    "reason": "✨ " + str(g.get("why") or "yapay zekâ önerisi")[:120], "ai": True})
    return {"suggestions": out}


# ---------------------------------------------------------------- izleme ve bildirim
STATE = D.DATA_DIR / "organize-state.json"


def state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"notified": [], "last_day": "", "notify_id": 0, "snapshot": []}


def save_state(st):
    STATE.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")


def snapshot():
    names = []
    for s in D.load_rules().get("sources", ["~/Desktop", "~/Downloads"]):
        try:
            names += [s + "/" + n for n in os.listdir(D.expand(s)) if not n.startswith(".")]
        except OSError:
            pass
    return sorted(names)


NOTIFY_HOOK = None  # sunucu ayarlar: bildirim Daypad.app'in kendisinden gitsin (tiklayinca Daypad acilsin)


def notify(text):
    if NOTIFY_HOOK:
        return NOTIFY_HOOK("Daypad", text, "organize")
    import host as H
    H.notify("Daypad", text, subtitle="Düzenleme")


def check(plan, settings, fire=True):
    """Bekleyenlere bakıp ayara göre (gün sonu / eşik) bildirim kararı verir. Hiçbir dosyaya dokunmaz."""
    cfg = settings.get("organize") or {}
    mode = cfg.get("notify", "daily")
    st = state()
    moves = [i for i in plan["items"] if i["kind"] == "move"]
    pending = {i["src"] for i in moves}
    recent = [i for i in plan["items"] if i["kind"] == "keep" and "saatte" in (i.get("note") or "")]
    notified = set(st.get("notified", [])) & pending
    new = pending - notified
    go = False
    if mode == "threshold" and len(new) >= int(cfg.get("threshold", 5)):
        go = True
    elif mode == "daily" and pending and st.get("last_day") != time.strftime("%Y-%m-%d") and time.strftime("%H:%M") >= cfg.get("time", "17:30"):
        go = True
    if fire and go:
        n = len(pending)
        notify(f"{n} dosya düzenlenmeyi bekliyor — önizlemek için Daypad'i aç. Onayın olmadan hiçbir şey taşınmaz.")
        st.update(notified=sorted(pending), last_day=time.strftime("%Y-%m-%d"), notify_id=int(st.get("notify_id", 0)) + 1)
        save_state(st)
    return {"pending": len(pending), "new": len(new), "recent": len(recent), "notify_id": st.get("notify_id", 0),
            "mode": mode, "unmatched": sum(1 for i in plan["items"] if i["kind"] == "unmatched")}


# ---------------------------------------------------------------- içerik tabanlı öneri (yerel; içerik dışarı çıkmaz)
TEXTY = {"pdf", "jpg", "jpeg", "png", "heic", "tiff", "tif", "webp", "docx", "xlsx", "pptx", "txt", "md", "csv"}
GENERIC_TOPS = {"Medya", "Arsiv", "Gecici", "Kopyalar", "Kurulum"}
STOP_TXT = set("""icin olan olarak gibi daha veya ancak sonra once kadar bile bunu buna bunlar sizin bizim sadece cunku ayni
with this that from have will your there their which about would were been into more also than then them they what when
where http https www com sayfa page""".split())
_txt_cache = {}
N_DOCS = [1]


def _texts(paths):
    """{path: folded text}; PDF/görsel -> textract (OCR), Office -> ooxml, düz metin. Önbellekli."""
    import subprocess
    out, need = {}, []
    for p in paths:
        try:
            k = (p, os.stat(p).st_mtime)
        except OSError:
            continue
        if k in _txt_cache:
            out[p] = _txt_cache[k]
            continue
        ext = os.path.splitext(p)[1][1:].lower()
        if ext in ("docx", "xlsx", "pptx"):
            try:
                t = D.ooxml_text(Path(p), ext) or ""
            except Exception:
                t = ""
            _txt_cache[k] = out[p] = t[:20000]
        elif ext in ("txt", "md", "csv"):
            try:
                t = D.plain_text(Path(p), ext) or ""
            except Exception:
                t = ""
            _txt_cache[k] = out[p] = t[:20000]
        else:
            need.append((p, k))
    if need and D.TEXTRACT.exists():
        try:
            r = subprocess.run([str(D.TEXTRACT)], input="\n".join(p for p, _ in need) + "\n", capture_output=True, text=True, timeout=120)
            got = {}
            for line in r.stdout.splitlines():
                try:
                    rec = json.loads(line)
                    got[rec["path"]] = (rec.get("text") or "")[:20000]
                except ValueError:
                    pass
            for p, k in need:
                _txt_cache[k] = out[p] = got.get(p, "")
        except Exception:
            pass
    return out


def _keywords(text, n=14):
    from collections import Counter
    words = [w for w in re.findall(r"[a-z]{4,}", text) if w not in STOP_TXT and w not in STOP]
    c = Counter(words)
    return [w for w, _ in sorted(c.items(), key=lambda kv: (-kv[1] * min(len(kv[0]), 9), kv[0]))[:n]]


def content_suggest(plan, limit=20):
    if not D.reads_contents():
        return {"suggestions": [], "unsure": [], "disabled": True}
    root = str(Path(plan.get("dest_root") or D.ROOT_DIR))
    cand = [i for i in plan["items"] if not i.get("is_dir") and os.path.splitext(i["name"])[1][1:].lower() in TEXTY and i.get("size", 0) < 60_000_000
            and not i.get("predict_private") and not D.private_path(i["src"])
            and (i["kind"] == "unmatched" or i.get("recent") or (i["kind"] == "move" and not i.get("private")
                 and i.get("category", "").split("/")[0] in GENERIC_TOPS))][:limit]
    if not cand:
        return {"suggestions": []}
    raw = _texts([i["src"] for i in cand])
    texts = {k: D.fold(v) for k, v in raw.items()}
    c = D.db()
    N_DOCS[0] = c.execute("SELECT count(*) FROM files").fetchone()[0] or 1
    out = []
    for it in cand:
        kws = _keywords(texts.get(it["src"], ""))
        if len(kws) < 3:
            continue
        q = " OR ".join(f'"{w}"' for w in kws)
        try:
            rows = c.execute("""SELECT f.path, bm25(fts, 1.0, 1.0, 1.0) FROM fts JOIN files f ON f.id = fts.rowid
                                WHERE fts MATCH ? AND f.path LIKE ? AND f.is_dir = 0 ORDER BY 2 LIMIT 80""", (q, root + "/%")).fetchall()
        except Exception:
            continue
        agg = {}
        for path, rank in rows:
            rel = os.path.relpath(os.path.dirname(path), root)
            if rel.startswith("..") or rel == "." or "Kasa.sparsebundle" in rel:
                continue
            rel = os.sep.join(rel.split(os.sep)[:3])
            agg[rel] = agg.get(rel, 0) + (-rank)
        if not agg:
            continue
        ranked = sorted(agg.items(), key=lambda kv: -kv[1])
        best, bs = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0
        if bs < 3 or bs < 1.3 * second:
            continue
        # güven: dosyanın AYIRT EDİCİ kelimelerinin (idf ağırlıklı) en az %45'i hedef klasörde de geçmeli
        import math
        like = os.path.join(root, best) + "/%"
        tot, got, hits = 0.0, 0.0, []
        for w in kws:
            df = c.execute("SELECT count(*) FROM fts WHERE fts MATCH ?", (f'content:"{w}"',)).fetchone()[0]
            idf = math.log(1 + N_DOCS[0] / max(1, df))
            tot += idf
            try:
                n_in = c.execute("SELECT count(*) FROM fts JOIN files f ON f.id=fts.rowid WHERE fts MATCH ? AND f.path LIKE ?", (f'"{w}"', like)).fetchone()[0]
            except Exception:
                n_in = 0
            if n_in:
                got += idf
                hits.append(w)
        if not tot or got / tot < 0.45 or len(hits) < 3:
            continue
        cur = it.get("category") or it.get("predict") or ""
        if cur and (cur == best.replace(os.sep, "/") or cur.startswith(best.replace(os.sep, "/") + "/")):
            continue
        out.append({"id": uuid.uuid4().hex[:8], "kind": "content", "folder": best.replace(os.sep, "/"),
                    "files": [{"src": it["src"], "name": it["name"], "recent": bool(it.get("recent"))}],
                    "rule": {"to": best.replace(os.sep, "/"), "name": []}, "once": True, "current": cur,
                    "reason": f"içeriğinde “{', '.join(hits[:4])}” gibi kelimeler var; ~/{Path(root).name}/{best} içindeki dosyalara benziyor"})
    done = {f["src"] for x in out for f in x["files"]}
    unsure = [{"src": i["src"], "name": i["name"], "current": i.get("category") or i.get("predict") or "", "recent": bool(i.get("recent")),
               "excerpt": re.sub(r"\s+", " ", raw.get(i["src"]) or "").strip()[:140]} for i in cand if i["src"] not in done]
    return {"suggestions": out, "unsure": unsure}


AI_CONTENT_SYS = (AI_SYS.replace("You get ONLY file names (no contents)", "You get file names with a SHORT excerpt of their text (OCR or document text)")
                  .replace("Leave out files you are unsure about.", "Give EVERY file a folder (best guess); start 'why' with 'emin:' or 'tahmin:'."))


def ai_content_suggest(plan, limit=15, srcs=None):
    """Kullanıcı açıkça onaylarsa: dosya adı + metninden kısa parça yapay zekâya gider."""
    import aitools as AT
    if not D.reads_contents():
        raise PermissionError("dosya içeriklerini okuma ayarı kapalı")
    items = [i for i in plan["items"] if not i.get("is_dir") and not i.get("predict_private") and not D.private_path(i["src"]) and (i["kind"] == "unmatched" or i.get("recent") or
             (i["kind"] == "move" and not i.get("private") and i.get("category", "").split("/")[0] in GENERIC_TOPS))]
    if srcs:
        items = [i for i in items if i["src"] in set(srcs)]
    items = items[:limit]
    if not items:
        return {"suggestions": []}
    texts = {k: re.sub(r"\s+", " ", v) for k, v in _texts([i["src"] for i in items if os.path.splitext(i["name"])[1][1:].lower() in TEXTY]).items()}
    root = Path(plan.get("dest_root") or D.ROOT_DIR)
    folders = [f.replace(os.sep, "/") for f, _ in _folders(root, 2)]
    payload = {"files": [{"name": i["name"], "excerpt": (texts.get(i["src"]) or "")[:500]} for i in items], "existing_folders": folders[:200]}
    raw = AT._run(AI_CONTENT_SYS, json.dumps(payload, ensure_ascii=False), timeout=150)
    m = re.search(r"\{[\s\S]*\}", raw)
    data = json.loads(m.group(0)) if m else {"groups": []}
    by = {i["name"]: i for i in items}
    out = []
    for g in data.get("groups", [])[:20]:
        try:
            folder = _safe_folder(g.get("folder"))
        except Exception:
            continue
        fs = [by[n] for n in g.get("files", []) if n in by]
        if not fs:
            continue
        out.append({"id": uuid.uuid4().hex[:8], "kind": "existing" if folder in folders else "new", "folder": folder,
                    "files": [{"src": f["src"], "name": f["name"], "recent": bool(f.get("recent"))} for f in fs],
                    "rule": {"to": folder, "name": []}, "once": True, "current": fs[0].get("category") or fs[0].get("predict") or "",
                    "reason": "✨ " + str(g.get("why") or "içeriğe göre yapay zekâ önerisi")[:140], "ai": True})
    return {"suggestions": out}
