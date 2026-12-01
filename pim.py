"""Takvim, posta ve iTerm koprusu.

- Takvim: 'Duzen Takvim.app' (EventKit, salt okunur) — macOS Takvim'e ekli tum hesaplar (Google dahil).
- Posta: Mail uygulamasi uzerinden (JXA), sadece okuma. Mail kapaliysa (ayar acik ise) gizli baslatilir.
- iTerm: AppleScript ile pencere/sekme ac, klasore git, komut yapistir (calistirmadan) ya da calistir.
"""
import json
import os
import shlex
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import duzen as D

CAL_APP = next((p for p in (D.APP_DIR / "bin" / "Duzen Takvim.app", D.APP_DIR / "bin" / "Daypad Takvim.app") if p.exists()), D.APP_DIR / "bin" / "Daypad Takvim.app")  # eski ad: takvim izni korunur
_cal = {"t": 0, "data": None}
_mail = {"t": 0, "data": None}
_lock = threading.Lock()


def calendar(days=7, force=False):
    with _lock:
        if not force and _cal["data"] is not None and time.time() - _cal["t"] < 60:
            return _cal["data"]
        if not CAL_APP.exists():
            return {"error": "takvim yardimcisi yok", "events": []}
        fd, out = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(out)
        try:
            subprocess.run(["open", "-W", "-g", "-n", str(CAL_APP), "--args", str(days), "--out", out], timeout=90)
            data = json.loads(Path(out).read_text()) if os.path.exists(out) else {"error": "takvim okunamadi", "events": []}
        except (subprocess.TimeoutExpired, ValueError) as e:
            data = {"error": f"takvim okunamadi: {e}", "events": []}
        finally:
            if os.path.exists(out):
                os.unlink(out)
        _cal.update(t=time.time(), data=data)
        _remember(data.get("events") or [])
        return data


CAL_HIST = D.DATA_DIR / "cal-history.json"


def _remember(events):
    """Haftalık özet için: bugünün (kabul edilmiş / reddedilmemiş) toplantılarını yerel geçmişe ekle (60 gün)."""
    try:
        today = time.strftime("%Y-%m-%d")
        try:
            h = json.loads(CAL_HIST.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            h = {}
        for e in events:
            st = e.get("start") or ""
            loc = time.strftime("%Y-%m-%d", time.localtime(_iso(st))) if st else ""
            if e.get("allDay") or loc != today or e.get("status") == "declined":
                continue
            h[(e.get("id") or "") + "|" + st] = {"title": e.get("title"), "start": st, "end": e.get("end"), "attendees": e.get("attendees")}
        cut = time.time() - 60 * 86400
        h = {k: v for k, v in h.items() if _iso(v["start"]) > cut}
        CAL_HIST.write_text(json.dumps(h, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _iso(s):
    import datetime as _dt
    try:
        return _dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0


def meetings_since(ts):
    try:
        h = json.loads(CAL_HIST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    xs = [v for v in h.values() if ts <= _iso(v["start"]) <= time.time()]
    return sorted(xs, key=lambda v: v["start"])


MAIL_JS = r'''
function run(argv) {
  const n = parseInt(argv[0] || "15");
  const M = Application("Mail");
  const accounts = [];
  try { M.accounts().forEach(a => { try { accounts.push({name: a.name(), emails: a.emailAddresses(), enabled: a.enabled()}); } catch (e) {} }); } catch (e) {}
  const inbox = M.inbox, ms = inbox.messages;
  const total = ms.length, out = [];
  for (let i = 0; i < Math.min(n, total); i++) {
    const m = ms[i];
    try {
      out.push({subject: m.subject(), sender: m.sender(), date: m.dateReceived().toISOString(),
                read: m.readStatus(), flagged: m.flaggedStatus(), id: m.messageId()});
    } catch (e) {}
  }
  let unread = 0; try { unread = inbox.unreadCount(); } catch (e) {}
  return JSON.stringify({accounts: accounts, unread: unread, total: total, messages: out});
}
'''


def mail_running():
    return subprocess.run(["pgrep", "-x", "Mail"], capture_output=True).returncode == 0


def mail(n=15, force=False, autolaunch=None):
    st = D.load_settings().get("mail", {})
    autolaunch = st.get("autolaunch", False) if autolaunch is None else autolaunch
    with _lock:
        if not force and _mail["data"] is not None and time.time() - _mail["t"] < 45:
            return _mail["data"]
        if not mail_running():
            if not autolaunch:
                return {"state": "closed", "messages": [], "unread": 0, "accounts": []}
            subprocess.run(["open", "-g", "-j", "-a", "Mail"])  # gizli, one gelmeden
            for _ in range(30):
                time.sleep(0.5)
                if mail_running():
                    break
            time.sleep(2)
        try:
            r = subprocess.run(["osascript", "-l", "JavaScript", "-e", MAIL_JS, str(n)],
                               capture_output=True, text=True, timeout=60)
            if r.returncode != 0:
                data = {"state": "error", "error": r.stderr.strip()[:300], "messages": [], "unread": 0, "accounts": []}
            else:
                data = json.loads(r.stdout)
                data["state"] = "ok" if data.get("accounts") else "noaccount"
                data["messages"].sort(key=lambda m: m.get("date", ""), reverse=True)
        except (subprocess.TimeoutExpired, ValueError) as e:
            data = {"state": "error", "error": str(e), "messages": [], "unread": 0, "accounts": []}
        _mail.update(t=time.time(), data=data)
        return data


MSG_JS = r'''
function run(argv) {
  const idx = parseInt(argv[0]), id = argv[1], mark = argv[2] === "1";
  const M = Application("Mail"), ms = M.inbox.messages;
  let m = null;
  try { const c = ms[idx]; if (c.messageId() === id) m = c; } catch (e) {}
  if (!m) { try { const r = ms.whose({messageId: id})(); if (r.length) m = r[0]; } catch (e) {} }
  if (!m) return JSON.stringify({error: "e-posta bulunamadi (silinmis ya da tasinmis olabilir)"});
  const o = {subject: m.subject(), sender: m.sender(), date: m.dateReceived().toISOString(), read: m.readStatus(), to: [], cc: []};
  try { o.to = m.toRecipients().map(r => { try { return (r.name() ? r.name() + " " : "") + "<" + r.address() + ">"; } catch (e) { return ""; } }); } catch (e) {}
  try { o.cc = m.ccRecipients().map(r => { try { return (r.name() ? r.name() + " " : "") + "<" + r.address() + ">"; } catch (e) { return ""; } }); } catch (e) {}
  try { o.source = m.source(); } catch (e) { o.source = ""; }
  if (!o.source) { try { o.content = m.content(); } catch (e) {} }
  if (mark && !o.read) { try { m.readStatus = true; } catch (e) {} }
  return JSON.stringify(o);
}
'''


def mail_message(idx, msg_id, mark=True):
    """Tek bir e-postanin icerigi: HTML/duz metin govde, cid gorselleri gomulu, ekler listesi."""
    import base64
    import email
    import email.policy
    if not mail_running():
        return {"error": "Mail uygulamasi kapali; Posta kartindan arka planda baslatabilirsin"}
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e", MSG_JS, str(int(idx)), msg_id, "1" if mark else "0"],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return {"error": r.stderr.strip()[:300]}
    o = json.loads(r.stdout)
    if o.get("error"):
        return o
    src = o.pop("source", "") or ""
    out = {k: o.get(k) for k in ("subject", "sender", "date", "to", "cc")}
    out["html"], out["text"], out["attachments"] = None, o.get("content"), []
    if src:
        msg = email.message_from_string(src, policy=email.policy.default)
        try:
            hp = msg.get_body(preferencelist=("html",))
            tp = msg.get_body(preferencelist=("plain",))
            out["html"] = hp.get_content() if hp else None
            out["text"] = tp.get_content() if tp else out["text"]
        except Exception:  # bozuk MIME: duz metne dus
            out["text"] = out["text"] or src[:200000]
        budget = 3_000_000
        for part in msg.walk():
            cid = (part.get("Content-ID") or "").strip("<> ")
            if cid and part.get_content_maintype() == "image" and out["html"] and f"cid:{cid}" in out["html"]:
                data = part.get_payload(decode=True) or b""
                if len(data) <= budget:
                    budget -= len(data)
                    out["html"] = out["html"].replace(f"cid:{cid}", f"data:{part.get_content_type()};base64,{base64.b64encode(data).decode()}")
        try:
            for att in msg.iter_attachments():
                fn = att.get_filename()
                if fn:
                    payload = att.get_payload(decode=True) or b""
                    out["attachments"].append({"name": fn, "size": len(payload), "type": att.get_content_type()})
        except Exception:
            pass
    if out["html"] and len(out["html"]) > 2_000_000:
        out["html"] = None
    if out["text"] and len(out["text"]) > 400_000:
        out["text"] = out["text"][:400_000] + "\n…"
    with _lock:
        if mark and _mail["data"]:
            for m in _mail["data"].get("messages", []):
                if m.get("id") == msg_id and not m.get("read"):
                    m["read"] = True
                    _mail["data"]["unread"] = max(0, _mail["data"].get("unread", 1) - 1)
    return out


# ---------------------------------------------------------------- iTerm

def iterm_theme():
    """iTerm varsayilan profilinin yazi tipi ve renkleri (yerlesik terminal ayni gorunsun)."""
    import plistlib
    f = Path.home() / "Library" / "Preferences" / "com.googlecode.iterm2.plist"
    try:
        d = plistlib.load(open(f, "rb"))
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    bms = d.get("New Bookmarks", [])
    b = next((x for x in bms if x.get("Guid") == d.get("Default Bookmark Guid")), bms[0] if bms else None)
    if not b:
        return None

    def hx(c):
        if not c:
            return None
        return "#%02x%02x%02x" % tuple(int(round(min(1, max(0, c.get(k, 0))) * 255))
                                         for k in ("Red Component", "Green Component", "Blue Component"))
    names = ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"]
    theme = {"background": hx(b.get("Background Color")), "foreground": hx(b.get("Foreground Color")),
             "cursor": hx(b.get("Cursor Color")), "selectionBackground": hx(b.get("Selection Color"))}
    for i in range(16):
        key = names[i % 8] if i < 8 else "bright" + names[i % 8].capitalize()
        theme[key] = hx(b.get(f"Ansi {i} Color"))
    font = (b.get("Normal Font") or "Menlo 13").rsplit(" ", 1)
    try:
        size = float(font[1])
    except (IndexError, ValueError):
        size = 13
    fam = font[0].replace("-Regular", "").replace("Regular", "").strip("-")
    return {"theme": {k: v for k, v in theme.items() if v}, "font": fam, "size": size,
            "lineHeight": float(b.get("Vertical Spacing", 1.0) or 1.0), "profile": b.get("Name", "Default")}


ITERM_AS = r'''
on run argv
  set act to item 1 of argv
  set txt to item 2 of argv
  tell application "iTerm"
    activate
    set newWin to false
    if (count of windows) = 0 then
      create window with default profile
      set newWin to true
    end if
    if (act is "tab" or act is "tabrun") and not newWin then
      tell current window to create tab with default profile
    end if
    tell current session of current window
      if act is "paste" then
        write text txt newline NO
      else if txt is not "" then
        write text txt
      end if
    end tell
  end tell
end run
'''


def iterm(action, text="", cwd=None):
    if action not in ("open", "tab", "tabrun", "paste"):
        raise ValueError("gecersiz iTerm eylemi")
    if not os.path.exists("/Applications/iTerm.app"):
        raise FileNotFoundError("iTerm kurulu degil")
    if cwd:
        text = f"cd {shlex.quote(cwd)}" + (f" && {text}" if text else "")
    r = subprocess.run(["osascript", "-e", ITERM_AS, action, text], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:300] or "iTerm'e ulasilamadi")
