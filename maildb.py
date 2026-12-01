"""Daypad posta motoru — Mail.app'in YEREL veritabanindan okur, islemleri Mail'e yaptirir.

Okuma (hizli, ms): ~/Library/Mail/V*/MailData/Envelope Index (SQLite, SALT OKUNUR acilir) + .emlx dosyalari.
Yazma (tek tek, ~0.3 sn): Mail uygulamasi (JXA/AppleScript) — okundu, yildiz, arsiv, cop, gonder.
Gereken izin: Daypad sunucusunu baslatan uygulamaya (iTerm) Tam Disk Erisimi.
Mail'in dosyalarina ASLA yazilmaz. Kalici silme yok; 'cop' Mail'in cop kutusuna tasir.
"""
import base64
import email
import email.policy
import html as htmllib
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import unquote

MAIL = Path.home() / "Library" / "Mail"
_lock = threading.Lock()
_paths = {"t": 0, "map": {}}
_snips = {}
_acc = {"t": 0, "list": []}

FOLDER_KEYS = [  # (anahtar, url son ek(leri)) — Gmail + genel IMAP adlari
    ("INBOX", ["inbox"]),
    ("IMPORTANT", ["[gmail]/important", "important"]),
    ("SENT", ["[gmail]/sent mail", "sent mail", "sent messages", "sent", "gönderilenler", "sent items"]),
    ("DRAFT", ["[gmail]/drafts", "drafts", "taslaklar"]),
    ("ALL", ["[gmail]/all mail", "all mail", "archive", "arşiv"]),
    ("SPAM", ["[gmail]/spam", "spam", "junk", "junk e-mail", "önemsiz"]),
    ("TRASH", ["[gmail]/trash", "trash", "deleted messages", "deleted items", "çöp"]),
    ("STARRED", ["[gmail]/starred", "starred"]),
]
HIDDEN = {"notes", "sendlater", "outbox"}


def fold(s):
    s = (s or "").replace("ı", "i").replace("İ", "i").replace("I", "i")
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def vdir():
    vs = sorted([p for p in MAIL.glob("V*") if p.is_dir() and p.name[1:].isdigit()], key=lambda p: int(p.name[1:]))
    return vs[-1] if vs else None


def db():
    v = vdir()
    if not v:
        raise FileNotFoundError("Mail verisi yok")
    c = sqlite3.connect(f"file:{v / 'MailData' / 'Envelope Index'}?mode=ro", uri=True, timeout=5)
    c.create_function("fold", 1, fold, deterministic=True)
    return c


def status():
    try:
        c = db()
        n = c.execute("select count(*) from messages").fetchone()[0]
        accs = accounts()
        return {"connected": True, "messages": n, "email": (accs[0]["emails"] or [""])[0] if accs else "",
                "accounts": accs, "mailRunning": mail_running()}
    except (sqlite3.Error, PermissionError, FileNotFoundError, OSError) as e:
        denied = "authorization" in str(e).lower() or isinstance(e, PermissionError) or "unable to open" in str(e).lower()
        return {"connected": False, "reason": "fda" if denied else "nodata", "error": str(e)[:200]}


# ---------------------------------------------------------------- Mail uygulamasi

def mail_running():
    return subprocess.run(["pgrep", "-x", "Mail"], capture_output=True).returncode == 0


def ensure_mail():
    """Mail kapaliysa gizli baslat (pencere acmadan) — e-postalari indiren motor o."""
    if not mail_running():
        subprocess.run(["open", "-g", "-j", "-a", "Mail"])


def _js(script, *args, timeout=60):
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e", script, *[str(a) for a in args]],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        err = r.stderr.strip()
        if "-1743" in err or "Not authorized" in err:
            err = "Mail'i kontrol etme izni yok (Sistem Ayarları › Gizlilik › Otomasyon)"
        raise RuntimeError(err[-300:] or "Mail hatasi")
    return r.stdout.strip()


def accounts():
    if time.time() - _acc["t"] < 600 and _acc["list"]:
        return _acc["list"]
    try:
        out = json.loads(_js('JSON.stringify(Application("Mail").accounts().map(a=>({id:a.id(),name:a.name(),emails:a.emailAddresses(),full:(()=>{try{return a.fullName()}catch(e){return ""}})()})))', timeout=20))
    except Exception:
        out = []
    _acc.update(t=time.time(), list=out)
    return out


def _acct_of(url):
    m = re.match(r"^\w+://([^/]+)/", url or "")
    uid = m.group(1) if m else ""
    for a in accounts():
        if a["id"] == uid:
            return a["name"]
    return accounts()[0]["name"] if accounts() else "Google"


def _mbname(url):
    """Mail'in betik adiyla tam yol: 'INBOX', '[Gmail]/All Mail'."""
    return unquote(re.sub(r"^\w+://[^/]+/", "", url or ""))


# ---------------------------------------------------------------- klasorler

def _mailboxes(c):
    rows = c.execute("select ROWID, url, unread_count, total_count from mailboxes").fetchall()
    out = {}
    for rid, url, unread, total in rows:
        path = unquote(re.sub(r"^\w+://[^/]+/", "", url or "")).lower()
        if path.split("/")[-1] in HIDDEN:
            continue
        key = None
        for k, names in FOLDER_KEYS:
            if path in names or path.split("/")[-1] in names:
                key = k
                break
        out[rid] = {"rid": rid, "url": url, "key": key or f"mb:{rid}", "name": _mbname(url).split("/")[-1], "full": _mbname(url), "path": path}
    return out


def _cond(c, label):
    """Bir klasordeki mesajlar icin SQL kosulu + parametreler."""
    mbs = _mailboxes(c)
    if label == "STARRED":
        return "m.flagged=1", []
    ids = [rid for rid, mb in mbs.items() if mb["key"] == label]
    if not ids:
        return "0", []
    ph = ",".join("?" * len(ids))
    return f"(m.mailbox IN ({ph}) OR m.ROWID IN (SELECT message_id FROM labels WHERE mailbox_id IN ({ph})))", ids + ids


def labels():
    c = db()
    mbs = _mailboxes(c)
    out, seen = [], set()
    for k, _ in FOLDER_KEYS + [("STARRED", [])]:
        if k in seen:
            continue
        seen.add(k)
        if k != "STARRED" and not any(mb["key"] == k for mb in mbs.values()):
            if k != "ALL":
                continue
        cond, ps = _cond(c, k)
        unread = c.execute(f"select count(distinct m.conversation_id) from messages m where m.deleted=0 and m.read=0 and {cond}", ps).fetchone()[0]
        out.append({"id": k, "name": k, "type": "system", "unread": unread})
    for rid, mb in mbs.items():
        if mb["key"].startswith("mb:"):
            cond, ps = _cond(c, mb["key"])
            unread = c.execute(f"select count(distinct m.conversation_id) from messages m where m.deleted=0 and m.read=0 and {cond}", ps).fetchone()[0]
            out.append({"id": mb["key"], "name": mb["name"], "type": "user", "unread": unread})
    return out


# ---------------------------------------------------------------- arama sozdizimi

def _search(q):
    """'from:ali has:attachment is:unread rapor' -> (sql, params)"""
    parts, ps = [], []
    for tok in re.findall(r'(\w+:"[^"]*"|\w+:\S+|"[^"]*"|\S+)', q or ""):
        k, _, v = tok.partition(":") if re.match(r"^(from|to|subject|is|has|cc):", tok) else ("", "", tok)
        v = fold(v.strip('"'))
        if not v:
            continue
        like = f"%{v}%"
        if k == "from":
            parts.append("(fold(sa.address) LIKE ? OR fold(sa.comment) LIKE ?)"); ps += [like, like]
        elif k in ("to", "cc"):
            parts.append("m.ROWID IN (SELECT r.message FROM recipients r JOIN addresses ra ON ra.ROWID=r.address WHERE fold(ra.address) LIKE ? OR fold(ra.comment) LIKE ?)"); ps += [like, like]
        elif k == "subject":
            parts.append("fold(s.subject) LIKE ?"); ps.append(like)
        elif k == "is" and v in ("unread", "okunmamis"):
            parts.append("m.read=0")
        elif k == "is" and v in ("read", "okunmus"):
            parts.append("m.read=1")
        elif k == "is" and v in ("starred", "yildizli", "flagged"):
            parts.append("m.flagged=1")
        elif k == "has" and v in ("attachment", "ek"):
            parts.append("m.ROWID IN (SELECT message FROM attachments)")
        else:
            parts.append("(fold(s.subject) LIKE ? OR fold(sa.address) LIKE ? OR fold(sa.comment) LIKE ? OR fold(sm.summary) LIKE ?)"); ps += [like] * 4
    return (" AND ".join(parts) or "1"), ps


# ---------------------------------------------------------------- liste

BASE = """FROM messages m LEFT JOIN subjects s ON s.ROWID=m.subject LEFT JOIN addresses sa ON sa.ROWID=m.sender
          LEFT JOIN summaries sm ON sm.ROWID=m.summary"""


def _addr(comment, address):
    return f"{comment} <{address}>" if comment else (address or "")


def list_threads(label="INBOX", q="", page=None, n=30, unread_only=False):
    c = db()
    off = int(page or 0)
    cond, ps = _cond(c, label)
    sq, sps = _search(q)
    having = "HAVING MIN(m.read)=0" if unread_only else ""
    rows = c.execute(f"""SELECT m.conversation_id, MAX(m.date_received) AS last, COUNT(*), MIN(m.read), MAX(m.flagged),
                         MAX(CASE WHEN m.ROWID IN (SELECT message FROM attachments) THEN 1 ELSE 0 END)
                         {BASE} WHERE m.deleted=0 AND {cond} AND {sq}
                         GROUP BY m.conversation_id {having} ORDER BY last DESC LIMIT ? OFFSET ?""",
                     ps + sps + [n + 1, off]).fetchall()
    more = len(rows) > n
    rows = rows[:n]
    threads = []
    imp_cond, imp_ps = _cond(c, "IMPORTANT")
    for cid, last, cnt, minread, star, att in rows:
        ms = c.execute(f"""SELECT m.ROWID, coalesce(s.subject,''), sa.comment, sa.address, m.date_received,
                           (SELECT 1 FROM messages m2 WHERE m2.ROWID=m.ROWID AND {imp_cond})
                           {BASE} WHERE m.deleted=0 AND m.conversation_id=? AND {cond} ORDER BY m.date_received""",
                       imp_ps + [cid] + ps).fetchall()
        if not ms:
            continue
        lastm = ms[-1]
        senders = []
        for r in ms:
            nm = (r[2] or (r[3] or "").split("@")[0]).split(" ")[0]
            if nm and nm not in senders:
                senders.append(nm)
        threads.append({"id": str(cid), "subject": (ms[0][1] or "(konu yok)"), "from": _addr(lastm[2], lastm[3]),
                        "senders": senders[-3:], "count": cnt, "snippet": snippet(lastm[0]), "date": last,
                        "unread": minread == 0, "starred": bool(star), "important": any(r[5] for r in ms),
                        "attach": bool(att), "last": lastm[0]})
    return {"threads": threads, "next": str(off + n) if more else None}


# ---------------------------------------------------------------- .emlx

def _emlx_map(force=False):
    with _lock:
        if force or not _paths["map"] or time.time() - _paths["t"] > 300:
            mp = {}
            v = vdir()
            for root, dirs, files in os.walk(v):
                if root.endswith("/Messages"):
                    for f in files:
                        if f.endswith(".emlx"):
                            try:
                                mp[int(f.split(".")[0])] = os.path.join(root, f)
                            except ValueError:
                                pass
            _paths.update(t=time.time(), map=mp)
        return _paths["map"]


def _emlx(rid):
    p = _emlx_map().get(rid) or _emlx_map(force=True).get(rid)
    if not p:
        return None, None
    data = open(p, "rb").read()
    first, _, rest = data.partition(b"\n")
    try:
        n = int(first.strip())
    except ValueError:
        return None, p
    return email.message_from_bytes(rest[:n], policy=email.policy.default), p


def _parts(msg, rid, path):
    """IMAP parca numaralariyla dolas; kismi emlx'te bos ek govdeleri Attachments/<rid>/<parca>/ altinda."""
    out = {"html": None, "text": None, "attachments": [], "inline": {}}
    att_dir = Path(path).parent.parent / "Attachments" / str(rid) if path else None

    def ext_file(num):
        d = att_dir / num if att_dir else None
        if d and d.is_dir():
            fs = [x for x in d.iterdir() if x.is_file()]
            return fs[0] if fs else None
        return None

    def walk(part, num):
        ct = part.get_content_type()
        if part.is_multipart():
            for i, ch in enumerate(part.iter_parts(), 1):
                walk(ch, f"{num}.{i}" if num else str(i))
            return
        num = num or "1"
        fn = part.get_filename()
        cid = (part.get("Content-ID") or "").strip("<> ")
        disp = (part.get("Content-Disposition") or "").lower()
        if ct == "text/html" and not fn and out["html"] is None and "attachment" not in disp:
            try:
                out["html"] = part.get_content()
            except Exception:
                out["html"] = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
            return
        if ct == "text/plain" and not fn and out["text"] is None and "attachment" not in disp:
            try:
                out["text"] = part.get_content()
            except Exception:
                out["text"] = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
            return
        if ct == "text/calendar" and out.get("ics") is None and "attachment" not in disp:  # davet (iTIP)
            data = part.get_payload(decode=True) or b""
            if not data:
                f = ext_file(num)
                data = f.read_bytes() if f and f.stat().st_size < 1_000_000 else b""
            out["ics"] = data.decode(part.get_content_charset() or "utf-8", "replace") if data else None
            return
        if fn or cid or ct.startswith(("image/", "application/")):
            data = part.get_payload(decode=True) or b""
            f = None
            if not data:
                f = ext_file(num)
            size = len(data) if data else (f.stat().st_size if f else 0)
            a = {"name": fn or (f.name if f else f"ek-{num}"), "type": ct, "att": num, "msg": str(rid), "size": size, "cid": cid}
            if cid and ct.startswith("image/") and size < 2_000_000:
                raw = data or (f.read_bytes() if f else b"")
                if raw:
                    out["inline"][cid] = f"data:{ct};base64,{base64.b64encode(raw).decode()}"
            out["attachments"].append(a)

    walk(msg, "")
    return out


def _html2text(h):
    h = re.sub(r"(?is)<(style|script|head).*?</\1>", " ", h or "")
    h = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", h)
    return htmllib.unescape(re.sub(r"<[^>]+>", " ", h))


def snippet(rid):
    if rid in _snips:
        return _snips[rid]
    s = ""
    try:
        p = _emlx_map().get(rid)
        if p and os.path.getsize(p) < 3_000_000:
            msg, path = _emlx(rid)
            if msg:
                pr = _parts(msg, rid, path)
                s = pr["text"] or _html2text(pr["html"] or "")
                s = re.sub(r"\s+", " ", s).strip()[:180]
    except Exception:
        s = ""
    if len(_snips) > 5000:
        _snips.clear()
    _snips[rid] = s
    return s


# ---------------------------------------------------------------- konusma

def get_thread(cid, label="INBOX", mark_read=True):
    c = db()
    excl = "" if label in ("TRASH", "SPAM") else "AND " + "NOT (" + _cond(c, "TRASH")[0] + ") AND NOT (" + _cond(c, "SPAM")[0] + ")"
    eps = ([] if label in ("TRASH", "SPAM") else _cond(c, "TRASH")[1] + _cond(c, "SPAM")[1])
    rows = c.execute(f"""SELECT m.ROWID, coalesce(s.subject,''), sa.comment, sa.address, m.date_received, m.read, m.flagged,
                        g.message_id_header, m.mailbox
                        {BASE} LEFT JOIN message_global_data g ON g.ROWID=m.global_message_id
                        WHERE m.deleted=0 AND m.conversation_id=? {excl} ORDER BY m.date_received""", [int(cid)] + eps).fetchall()
    msgs, unread_ids = [], []
    accs = accounts()
    my_emails = [e for a in accs for e in a.get("emails") or []]
    for rid, subj, cm, ad, date, read, flg, mid, mbx in rows:
        rec = {0: [], 1: [], 2: []}
        for t, rc, ra in c.execute("SELECT r.type, a.comment, a.address FROM recipients r JOIN addresses a ON a.ROWID=r.address WHERE r.message=? ORDER BY r.type, r.position", (rid,)):
            rec.setdefault(t, []).append(_addr(rc, ra))
        body = {"html": None, "text": None, "attachments": [], "inline": {}}
        refs, reply_to = "", ""
        try:
            msg, path = _emlx(rid)
            if msg:
                body = _parts(msg, rid, path)
                refs = msg.get("References", "") or ""
                reply_to = msg.get("Reply-To", "") or ""
        except Exception:
            pass
        html_ = body["html"]
        if html_:
            for k, uri in body["inline"].items():
                html_ = html_.replace(f"cid:{k}", uri)
        if not read:
            unread_ids.append(rid)
        msgs.append({"id": str(rid), "from": _addr(cm, ad), "to": ", ".join(rec.get(0, [])), "cc": ", ".join(rec.get(1, [])),
                     "replyTo": reply_to, "subject": subj, "date": date, "msgid": mid or "", "references": refs,
                     "labels": ([] if read else ["UNREAD"]) + (["STARRED"] if flg else []),
                     "snippet": snippet(rid), "html": html_ if html_ and len(html_) < 2_500_000 else None,
                     "text": (body["text"] or "")[:400_000] or None,
                     "attachments": [a for a in body["attachments"] if not (a["cid"] and a["cid"] in body["inline"] and html_ and a["cid"] in (body["html"] or ""))],
                     "downloaded": bool(body["html"] or body["text"]),
                     "invite": _invite(body.get("ics"), my_emails)})
    if mark_read and unread_ids:
        threading.Thread(target=lambda: _act_ids(db(), unread_ids, "read", label), daemon=True).start()  # her thread kendi baglantisi
    return {"id": str(cid), "messages": msgs, "subject": msgs[0]["subject"] if msgs else "",
            "me": (accs[0]["emails"] or [""])[0] if accs else ""}


# ---------------------------------------------------------------- islemler (Mail uzerinden)

ACT_JS = r'''
function run(argv) {
  const [acc, mbn, act, ids, allName, spamName] = argv;
  const M = Application("Mail"), A = M.accounts.byName(acc), mb = A.mailboxes.byName(mbn);
  const bad = [];
  ids.split(",").forEach(s => {
    const id = parseInt(s); let m = null;
    try { m = mb.messages.byId(id); m.subject(); } catch (e) {
      try { m = mb.messages.whose({id: id})[0]; m.subject(); } catch (e2) { bad.push(id); return; } }
    if (act === "read") m.readStatus = true;
    else if (act === "unread") m.readStatus = false;
    else if (act === "star") m.flaggedStatus = true;
    else if (act === "unstar") m.flaggedStatus = false;
    else if (act === "archive") M.move(m, {to: A.mailboxes.byName(allName)});
    else if (act === "inbox") M.move(m, {to: A.mailboxes.byName("INBOX")});
    else if (act === "trash") M.delete(m);
    else if (act === "spam") { m.junkMailStatus = true; M.move(m, {to: A.mailboxes.byName(spamName)}); }
  });
  return JSON.stringify({bad: bad});
}
'''


def _act_ids(c, ids, act, label):
    """Mesajlari bulundugu Mail kutusundan isle. Kutu: once etiket (INBOX vb.), yoksa mesajin kendi kutusu."""
    mbs = _mailboxes(c)
    by_box = {}
    for rid in ids:
        boxes = [r[0] for r in c.execute("SELECT mailbox_id FROM labels WHERE message_id=?", (rid,))]
        own = c.execute("SELECT mailbox FROM messages WHERE ROWID=?", (rid,)).fetchone()
        want = [b for b in boxes if b in mbs and mbs[b]["key"] == label] or [b for b in boxes if b in mbs and mbs[b]["key"] == "INBOX"] \
            or [b for b in boxes if b in mbs] or ([own[0]] if own else [])
        if want:
            by_box.setdefault(want[0], []).append(rid)
    all_name = next((mb["full"] for mb in mbs.values() if mb["key"] == "ALL"), "All Mail")
    spam_name = next((mb["full"] for mb in mbs.values() if mb["key"] == "SPAM"), "Spam")
    bad = []
    for box, rids in by_box.items():
        url = c.execute("SELECT url FROM mailboxes WHERE ROWID=?", (box,)).fetchone()[0]
        r = json.loads(_js(ACT_JS, _acct_of(url), _mbname(url), act, ",".join(map(str, rids)), all_name, spam_name, timeout=90) or "{}")
        bad += r.get("bad", [])
    return bad


def thread_action(cid, act, label="INBOX"):
    if act not in ("read", "unread", "star", "unstar", "archive", "inbox", "trash", "spam", "untrash", "notspam"):
        raise ValueError("bilinmeyen islem")
    c = db()
    real = {"untrash": "inbox", "notspam": "inbox"}.get(act, act)
    # geri alma: arsivlenmis e-posta artik "Tum Postalar"da, copteki "Cop"te
    src = {"untrash": "TRASH", "notspam": "SPAM", "inbox": "ALL"}.get(act, label)
    cond, ps = _cond(c, src)
    if act in ("star", "unstar"):  # yildiz: konusmanin son mesaji (Gmail gibi)
        ids = [r[0] for r in c.execute(f"SELECT m.ROWID FROM messages m WHERE m.deleted=0 AND m.conversation_id=? AND {cond} ORDER BY m.date_received DESC LIMIT 1", [int(cid)] + ps)]
    else:
        ids = [r[0] for r in c.execute(f"SELECT m.ROWID FROM messages m WHERE m.deleted=0 AND m.conversation_id=? AND {cond}", [int(cid)] + ps)]
    if not ids:
        return {"ok": True, "count": 0}
    bad = _act_ids(c, ids, real, src)
    if bad and len(bad) == len(ids):
        raise RuntimeError("Mail bu e-postaları bulamadı (henüz eşitlenmemiş olabilir)")
    return {"ok": True, "count": len(ids) - len(bad)}


# ---------------------------------------------------------------- gonderme (Mail uzerinden)

SEND_AS = r'''
on splitText(t)
  if t is "" then return {}
  set AppleScript's text item delimiters to linefeed
  set xs to text items of t
  set AppleScript's text item delimiters to ""
  return xs
end splitText

on run argv
  set mode to item 1 of argv
  set subj to item 2 of argv
  set body to item 3 of argv
  set tos to my splitText(item 4 of argv)
  set ccs to my splitText(item 5 of argv)
  set bccs to my splitText(item 6 of argv)
  set frm to item 7 of argv
  set accName to item 8 of argv
  set boxName to item 9 of argv
  set origId to item 10 of argv
  set atts to my splitText(item 11 of argv)
  set doWhat to item 12 of argv
  tell application "Mail"
    set msg to missing value
    if (mode is "reply" or mode is "replyall" or mode is "forward") and origId is not "" then
      try
        set orig to first message of mailbox boxName of account accName whose id is (origId as integer)
        if mode is "forward" then
          set msg to forward orig without opening window
        else if mode is "replyall" then
          set msg to reply orig without opening window with reply to all
        else
          set msg to reply orig without opening window
        end if
      end try
    end if
    if msg is missing value then set msg to make new outgoing message with properties {visible:false}
    tell msg
      set subject to subj
      set content to body
      delete every to recipient
      delete every cc recipient
      delete every bcc recipient
      repeat with a in tos
        make new to recipient at end of to recipients with properties {address:(a as string)}
      end repeat
      repeat with a in ccs
        make new cc recipient at end of cc recipients with properties {address:(a as string)}
      end repeat
      repeat with a in bccs
        make new bcc recipient at end of bcc recipients with properties {address:(a as string)}
      end repeat
      if frm is not "" then set sender to frm
    end tell
    repeat with p in atts
      tell content of msg
        make new attachment with properties {file name:(POSIX file (p as string)) as alias} at after last paragraph
      end tell
    end repeat
    if doWhat is "send" then
      send msg
    else if doWhat is "draft" then
      save msg
      close msg saving no
    else
      close msg saving no
    end if
  end tell
  return "ok"
end run
'''


def _addr_only(x):
    m = re.search(r"<([^>]+)>", x)
    return (m.group(1) if m else x).strip()


def send(b, draft=False, dry=False):
    from mailclient import UPLOADS
    mode = b.get("mode") or "new"
    if mode not in ("new", "reply", "replyall", "forward"):
        raise ValueError("gecersiz mod")
    ok = lambda a: re.match(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$", a)
    lists = {}
    for k in ("to", "cc", "bcc"):
        xs = [_addr_only(x) for x in (b.get(k) or []) if x.strip()]
        bad = [x for x in xs if not ok(x)]
        if bad:
            raise ValueError(f"gecersiz adres: {bad[0]}")
        lists[k] = xs
    if not draft and not dry and not any(lists.values()):
        raise ValueError("alici yok")
    atts = []
    for p in b.get("attachments") or []:
        rp = os.path.realpath(p)
        if not rp.startswith(str(UPLOADS.resolve()) + "/") or not os.path.exists(rp):
            raise PermissionError("gecersiz ek")
        atts.append(rp)
    body = b.get("body", "")
    if b.get("signature"):
        body += f"\n\n--\n{b['signature']}"
    if b.get("quoteText"):
        body += ("\n\n---------- İletilen ileti ----------\n" if mode == "forward" else "\n\n") + b["quoteText"]
    acc_name, box_name, orig = "", "", ""
    accs = accounts()
    me = (accs[0]["emails"] or [""])[0] if accs else ""
    acc_name = accs[0]["name"] if accs else ""
    if b.get("origId") and mode != "new":
        c = db()
        rid = int(b["origId"])
        row = c.execute("SELECT mailbox_id FROM labels WHERE message_id=? LIMIT 1", (rid,)).fetchone() or \
            c.execute("SELECT mailbox FROM messages WHERE ROWID=?", (rid,)).fetchone()
        if row:
            url = c.execute("SELECT url FROM mailboxes WHERE ROWID=?", (row[0],)).fetchone()[0]
            acc_name, box_name, orig = _acct_of(url), _mbname(url), str(rid)
    if b.get("fromEmail"):  # davet yaniti: daveti alan adresten gitsin
        for a in accs:
            if b["fromEmail"].lower() in [e.lower() for e in a.get("emails") or []]:
                me, acc_name = b["fromEmail"], acc_name if mode != "new" else a["name"]
    frm = f"{b.get('fromName')} <{me}>" if b.get("fromName") and me else me
    _js_as(SEND_AS, mode, b.get("subject", ""), body, "\n".join(lists["to"]), "\n".join(lists["cc"]), "\n".join(lists["bcc"]),
           frm, acc_name, box_name, orig, "\n".join(atts), "dry" if dry else ("draft" if draft else "send"))
    if not dry:
        for rp in atts:
            try:
                os.unlink(rp)
                os.rmdir(os.path.dirname(rp))
            except OSError:
                pass
    return {"ok": True, "draft": draft, "dry": dry}


def _js_as(script, *args, timeout=120):
    r = subprocess.run(["osascript", "-e", script, *[str(a) for a in args]], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        err = r.stderr.strip()
        if "-1743" in err:
            err = "Mail'i kontrol etme izni yok (Sistem Ayarları › Gizlilik › Otomasyon)"
        raise RuntimeError(err[-300:] or "Mail hatasi")
    return r.stdout.strip()


# ---------------------------------------------------------------- takvim davetleri

def _invite(ics, my_emails):
    if not ics:
        return None
    try:
        import invite
        return invite.for_me(ics, my_emails)
    except Exception:
        return None


def rsvp(rid, answer, dry=False):
    """Davete katilim yaniti: duzenleyene METHOD:REPLY .ics ekli e-posta (Mail uzerinden). Arayuz once onay alir."""
    import invite
    from mailclient import upload
    msg, path = _emlx(int(rid))
    if not msg:
        raise FileNotFoundError("e-posta bulunamadi")
    ics = _parts(msg, int(rid), path).get("ics")
    if not ics:
        raise ValueError("Davet dosyası henüz inmemiş — Mail'de e-postayı bir kez açıp tekrar dene")
    accs = accounts()
    mine = [e for a in accs for e in a.get("emails") or []]
    info = invite.for_me(ics, mine)
    if not info:
        raise ValueError("Bu e-postada yanıtlanabilir bir davet yok")
    me = info["attendee"] or (mine[0] if mine else "")
    name = next((a.get("full") for a in accs if me.lower() in [e.lower() for e in a.get("emails") or []]), "") or ""
    text, ev = invite.reply(ics, me, answer, name)
    import duzen as Dz
    lang = (Dz.load_settings().get("lang") or "tr")[:2]
    up = upload("invite.ics", base64.b64encode(text.encode("utf-8")).decode())
    b = {"mode": "new", "to": [ev["organizer"]], "subject": invite.subject(answer, ev, lang), "body": invite.body(answer, name, lang),
         "attachments": [up["path"]], "fromEmail": me}
    if dry:
        os.unlink(up["path"])
        os.rmdir(os.path.dirname(up["path"]))
        return {"ok": True, "dry": True, "to": ev["organizer"], "subject": b["subject"], "ics": text}
    send(b)
    return {"ok": True, "to": ev["organizer"], "answer": answer}


# ---------------------------------------------------------------- ek + kisiler + ozet

def attachment_file(rid, num):
    msg, path = _emlx(int(rid))
    if not msg:
        raise FileNotFoundError("e-posta bulunamadi")
    found = {}

    def walk(part, n):
        if part.is_multipart():
            for i, ch in enumerate(part.iter_parts(), 1):
                walk(ch, f"{n}.{i}" if n else str(i))
            return
        if (n or "1") == num:
            found["p"] = part
    walk(msg, "")
    p = found.get("p")
    if not p:
        raise FileNotFoundError("ek bulunamadi")
    data = p.get_payload(decode=True) or b""
    name = p.get_filename() or f"ek-{num}"
    if not data:
        d = Path(path).parent.parent / "Attachments" / str(rid) / num
        fs = [x for x in d.iterdir() if x.is_file()] if d.is_dir() else []
        if not fs:
            raise FileNotFoundError("ek henüz indirilmedi — Mail indirince tekrar dene")
        data, name = fs[0].read_bytes(), p.get_filename() or fs[0].name
    return name, data


def contacts(q="", limit=8):
    c = db()
    like = f"%{fold(q)}%"
    rows = c.execute("""SELECT a.address, a.comment, COUNT(*) n FROM recipients r JOIN addresses a ON a.ROWID=r.address
                        WHERE fold(a.address) LIKE ? OR fold(a.comment) LIKE ? GROUP BY a.ROWID ORDER BY n DESC LIMIT ?""",
                     (like, like, limit * 3)).fetchall()
    rows += c.execute("""SELECT a.address, a.comment, COUNT(*) n FROM messages m JOIN addresses a ON a.ROWID=m.sender
                         WHERE fold(a.address) LIKE ? OR fold(a.comment) LIKE ? GROUP BY a.ROWID ORDER BY n DESC LIMIT ?""",
                      (like, like, limit * 3)).fetchall()
    seen, out = set(), []
    for addr, cm, n in sorted(rows, key=lambda r: -r[2]):
        a = (addr or "").lower()
        if a in seen or re.search(r"no-?reply|notifications?@|mailer-daemon|bounce", a):
            continue
        seen.add(a)
        out.append({"addr": addr, "name": cm or "", "n": n})
        if len(out) >= limit:
            break
    return out


def inbox_brief(n=15):
    lst = list_threads("INBOX", n=n)
    c = db()
    cond, ps = _cond(c, "INBOX")
    unread = c.execute(f"select count(distinct m.conversation_id) from messages m where m.deleted=0 and m.read=0 and {cond}", ps).fetchone()[0]
    msgs = [{"id": t["id"], "thread": t["id"], "subject": t["subject"], "sender": t["from"],
             "date": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t["date"])), "read": not t["unread"],
             "snippet": t["snippet"], "count": t["count"]} for t in lst["threads"]]
    return {"state": "ok", "source": "maildb", "unread": unread, "messages": msgs, "accounts": accounts()}
