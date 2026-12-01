"""Daypad e-posta istemcisi — Mail.app arka planda motor (IMAP/SMTP, hesap girisleri), arayuz Daypad'de.

Okuma: toplu AppleScript (messages a thru b) ile hizli liste; tek mesaj icin kaynak (RFC822) Python'da ayristirilir.
Yazma: yanitla / tumunu yanitla / ilet / yeni / taslak; arsivle, cope tasi, okundu-okunmadi, yildiz; ek indir.
Silme: 'cop' Mail'in cop kutusuna tasir (Gmail'de 30 gun geri alinabilir); kalici silme yok.
"""
import json
import os
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path

import duzen as D

US, RS = "\x1f", "\x1e"
UPLOADS = D.DATA_DIR / "outbox-tmp"
_contacts = {}
_lock = threading.Lock()

BOX_NAMES = {"archive": ["All Mail", "Tüm Postalar", "Archive", "Arşiv"],
             "starred": ["Starred", "Yıldızlı"], "important": ["Important", "Önemli"]}

AS_BOX = r'''
on resolveBox(k)
  tell application "Mail"
    if k is "inbox" then return inbox
    if k is "sent" then return sent mailbox
    if k is "drafts" then return drafts mailbox
    if k is "trash" then return trash mailbox
    if k is "junk" then return junk mailbox
    set acc to first account
    if k is "archive" then set nms to {"All Mail", "Tüm Postalar", "Archive", "Arşiv"}
    if k is "starred" then set nms to {"Starred", "Yıldızlı"}
    if k is "important" then set nms to {"Important", "Önemli"}
    repeat with n in nms
      try
        set mb to mailbox (n as string) of acc
        get name of mb
        return mb
      end try
    end repeat
  end tell
  error "klasor yok: " & k
end resolveBox
'''

AS_LIST = AS_BOX + r'''
on run argv
  set k to item 1 of argv
  set a to (item 2 of argv) as integer
  set lim to (item 3 of argv) as integer
  set qq to item 4 of argv
  set onlyUnread to (item 5 of argv) is "1"
  set US to character id 31
  set RS to character id 30
  tell application "Mail"
    set mb to my resolveBox(k)
    set unr to unread count of mb
    if qq is "" and not onlyUnread then
      set total to count of messages of mb
      if a > total then return (total as string) & US & (unr as string) & RS
      set b to a + lim - 1
      if b > total then set b to total
      set ids to message id of messages a thru b of mb
      set subs to subject of messages a thru b of mb
      set snds to sender of messages a thru b of mb
      set dts to date received of messages a thru b of mb
      set rds to read status of messages a thru b of mb
      set fls to flagged status of messages a thru b of mb
    else
      if onlyUnread and qq is "" then
        set found to (messages of mb whose read status is false)
      else if onlyUnread then
        set found to (messages of mb whose read status is false and (subject contains qq or sender contains qq))
      else
        set found to (messages of mb whose subject contains qq or sender contains qq)
      end if
      set total to count of found
      set ids to {}
      set subs to {}
      set snds to {}
      set dts to {}
      set rds to {}
      set fls to {}
      set b to a + lim - 1
      if b > total then set b to total
      if a <= total then
        repeat with i from a to b
          set m to item i of found
          set end of ids to message id of m
          set end of subs to subject of m
          set end of snds to sender of m
          set end of dts to date received of m
          set end of rds to read status of m
          set end of fls to flagged status of m
        end repeat
      end if
    end if
  end tell
  set out to (total as string) & US & (unr as string) & RS
  repeat with i from 1 to count of ids
    set s to item i of subs
    if s is missing value then set s to ""
    set out to out & (item i of ids) & US & s & US & (item i of snds) & US & ((item i of dts) as «class isot» as string) & US & ((item i of rds) as string) & US & ((item i of fls) as string) & RS
  end repeat
  return out
end run
'''

AS_ACTION = AS_BOX + r'''
on run argv
  set k to item 1 of argv
  set theId to item 2 of argv
  set act to item 3 of argv
  set arg to item 4 of argv
  tell application "Mail"
    set mb to my resolveBox(k)
    set m to first message of mb whose message id is theId
    if act is "read" then
      set read status of m to true
    else if act is "unread" then
      set read status of m to false
    else if act is "flag" then
      set flagged status of m to true
    else if act is "unflag" then
      set flagged status of m to false
    else if act is "archive" then
      set read status of m to true
      move m to my resolveBox("archive")
    else if act is "inbox" then
      move m to mailbox "INBOX" of (first account)
    else if act is "trash" then
      delete m
    else if act is "junk" then
      set junk mail status of m to true
    else if act is "save" then
      set att to first mail attachment of m whose name is (item 5 of argv)
      save att in (POSIX file arg)
    end if
  end tell
  return "ok"
end run
'''

AS_SEND = AS_BOX + r'''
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
  set k to item 8 of argv
  set theId to item 9 of argv
  set atts to my splitText(item 10 of argv)
  set doSend to (item 11 of argv) is "send"
  tell application "Mail"
    set msg to missing value
    if mode is "reply" or mode is "replyall" or mode is "forward" then
      try
        set orig to first message of (my resolveBox(k)) whose message id is theId
        if mode is "forward" then
          set msg to forward orig without opening window
        else if mode is "replyall" then
          set msg to reply orig without opening window with reply to all
        else
          set msg to reply orig without opening window
        end if
      end try
    end if
    if msg is missing value then
      set msg to make new outgoing message with properties {visible:false}
    end if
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
    if doSend then
      send msg
    else
      save msg
      close msg saving no
    end if
  end tell
  return "ok"
end run
'''


def _osa(script, *args, js=False, timeout=60):
    cmd = ["osascript"] + (["-l", "JavaScript"] if js else []) + ["-e", script] + [str(a) for a in args]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        err = r.stderr.strip()
        if "-1743" in err or "Not authorized" in err:
            err = "Mail'i kontrol etme izni yok (Sistem Ayarları › Gizlilik › Otomasyon)"
        raise RuntimeError(err[:300] or "Mail hatasi")
    return r.stdout.rstrip("\n")


def running():
    return subprocess.run(["pgrep", "-x", "Mail"], capture_output=True).returncode == 0


def ensure_running(autolaunch=True):
    if running():
        return True
    if not autolaunch:
        return False
    subprocess.run(["open", "-g", "-j", "-a", "Mail"])
    for _ in range(40):
        time.sleep(0.5)
        if running():
            time.sleep(2)
            return True
    return False


def _remember(addr_field):
    m = re.match(r'\s*"?([^"<]*?)"?\s*<([^>]+)>', addr_field or "")
    name, addr = (m.group(1).strip(), m.group(2).strip().lower()) if m else ("", (addr_field or "").strip().lower())
    if "@" in addr and "noreply" not in addr and "no-reply" not in addr:
        c = _contacts.setdefault(addr, {"name": name, "n": 0})
        c["n"] += 1
        if name:
            c["name"] = name


def list_box(box="inbox", start=1, limit=30, query="", unread=False):
    if box not in ("inbox", "sent", "drafts", "trash", "junk", "archive", "starred", "important"):
        raise ValueError("bilinmeyen klasor")
    out = _osa(AS_LIST, box, int(start), int(limit), query or "", "1" if unread else "0", timeout=90)
    recs = [r for r in out.split(RS) if r]
    head = recs[0].split(US)
    total, unr = int(head[0] or 0), int(head[1] or 0) if len(head) > 1 else 0
    msgs = []
    for r in recs[1:]:
        f = r.split(US)
        if len(f) < 6:
            continue
        msgs.append({"id": f[0], "subject": f[1], "sender": f[2], "date": f[3], "read": f[4] == "true", "flagged": f[5] == "true", "box": box})
        _remember(f[2])
    msgs.sort(key=lambda m: m["date"], reverse=True)
    return {"box": box, "total": total, "unread": unr, "start": int(start), "messages": msgs}


def accounts():
    js = 'const M=Application("Mail");JSON.stringify(M.accounts().map(a=>({name:a.name(),emails:a.emailAddresses()})))'
    try:
        return json.loads(_osa(js, js=True))
    except Exception:
        return []


def action(box, msg_id, act, name=None):
    if act not in ("read", "unread", "flag", "unflag", "archive", "inbox", "trash", "junk"):
        raise ValueError("bilinmeyen islem")
    _osa(AS_ACTION, box, msg_id, act, "", "")
    return {"ok": True}


def save_attachment(box, msg_id, name, open_after=False):
    dl = Path.home() / "Downloads"
    base, ext = os.path.splitext(os.path.basename(name) or "ek")
    dst, n = dl / f"{base}{ext}", 1
    while dst.exists():  # asla ustune yazma
        n += 1
        dst = dl / f"{base} ({n}){ext}"
    _osa(AS_ACTION, box, msg_id, "save", str(dst), name, timeout=120)
    if open_after and dst.exists():
        import host as H
        H.open_path(dst)
    return {"ok": dst.exists(), "path": str(dst)}


def upload(name, data_b64):
    import base64
    raw = base64.b64decode(data_b64.split(",", 1)[-1])
    if len(raw) > 25 * 1024 * 1024:
        raise ValueError("ek 25 MB'tan buyuk olamaz")
    d = UPLOADS / uuid.uuid4().hex[:12]
    d.mkdir(parents=True, exist_ok=True)
    p = d / (os.path.basename(name) or "ek")
    p.write_bytes(raw)
    return {"path": str(p), "name": p.name, "size": len(raw)}


def send(b):
    mode = b.get("mode", "new")
    if mode not in ("new", "reply", "replyall", "forward"):
        raise ValueError("gecersiz mod")
    clean = lambda xs: [x.strip() for x in (xs or []) if re.match(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$", x.strip())]
    to, cc, bcc = clean(b.get("to")), clean(b.get("cc")), clean(b.get("bcc"))
    draft = b.get("draft")
    if not draft and not (to or cc or bcc):
        raise ValueError("alici yok")
    atts = []
    for p in b.get("attachments") or []:
        rp = os.path.realpath(p)
        if not rp.startswith(str(UPLOADS.resolve()) + "/") or not os.path.exists(rp):
            raise PermissionError("gecersiz ek")
        atts.append(rp)
    _osa(AS_SEND, mode, b.get("subject", ""), b.get("body", ""), "\n".join(to), "\n".join(cc), "\n".join(bcc),
         b.get("from", ""), b.get("box", "inbox"), b.get("id", ""), "\n".join(atts), "draft" if draft else "send", timeout=120)
    for a in to + cc + bcc:
        _remember(a)
    for rp in atts:  # gecici kopyalar (kullanicinin dosyasi degil)
        try:
            os.unlink(rp)
            os.rmdir(os.path.dirname(rp))
        except OSError:
            pass
    return {"ok": True, "draft": bool(draft)}


def contacts(q="", limit=8):
    q = (q or "").lower()
    xs = [{"addr": a, "name": c["name"], "n": c["n"]} for a, c in _contacts.items() if q in a or q in c["name"].lower()]
    return sorted(xs, key=lambda x: -x["n"])[:limit]
