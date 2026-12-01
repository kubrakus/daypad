"""Gmail API istemcisi (harici kutuphane yok; urllib).

- OAuth 2.0 'Desktop app' + PKCE + loopback (http://127.0.0.1:<port>/). Istemci JSON'u kullanicinin kendi Google Cloud projesinden.
- Kapsam: gmail.modify (oku, gonder, etiketle, cope tasi). Kalici silme kapsam disi.
- Refresh token macOS Anahtar Zinciri'nde ("Duzen Gmail"); access token sadece bellekte.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from email.utils import formataddr, getaddresses, make_msgid, parseaddr
from pathlib import Path

import duzen as D

CLIENT_FILE = D.DATA_DIR / "gmail-client.json"
KC_SERVICE = "Duzen Gmail"
SCOPE = "https://www.googleapis.com/auth/gmail.modify"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
_state = {"access": None, "exp": 0, "email": None, "pending": {}}
_lock = threading.Lock()
_contacts = {}


class NotConnected(Exception):
    pass


# ---------------------------------------------------------------- yapilandirma + anahtar zinciri

def client():
    try:
        d = json.loads(CLIENT_FILE.read_text())
        return d.get("installed") or d.get("web") or d
    except (OSError, ValueError):
        return None


def save_client(raw):
    d = json.loads(raw) if isinstance(raw, str) else raw
    c = d.get("installed") or d.get("web") or d
    if not c.get("client_id") or not c.get("client_secret"):
        raise ValueError("Bu dosya bir OAuth istemci JSON'u degil (client_id/client_secret yok)")
    if "web" in d:
        raise ValueError("Istemci turu 'Masaustu uygulamasi' (Desktop app) olmali, 'Web' degil")
    D.DATA_DIR.mkdir(parents=True, exist_ok=True)
    CLIENT_FILE.write_text(json.dumps(d))
    os.chmod(CLIENT_FILE, 0o600)


def _kc_get():
    import host as H
    v = H.secret_get(KC_SERVICE, "gmail") or H.secret_get(KC_SERVICE)  # eski kayit: hesap = e-posta adresi
    if not v:
        return None
    try:
        return json.loads(v.strip())
    except ValueError:
        return None


def _kc_set(obj):
    import host as H
    # oturum anahtarlari komut satirina yazilmaz (Anahtar Zinciri / Kimlik Bilgisi Yoneticisi)
    H.secret_set(KC_SERVICE, "gmail", json.dumps(obj), label="Duzen Gmail")


def _kc_del():
    import host as H
    H.secret_delete(KC_SERVICE, "gmail")
    H.secret_delete(KC_SERVICE)  # eski kayit


def status():
    kc = _kc_get()
    return {"configured": bool(client()), "connected": bool(kc and kc.get("refresh_token")),
            "email": (kc or {}).get("email")}


def logout():
    kc = _kc_get()
    if kc and kc.get("refresh_token"):
        try:
            urllib.request.urlopen(urllib.request.Request("https://oauth2.googleapis.com/revoke",
                                   data=urllib.parse.urlencode({"token": kc["refresh_token"]}).encode()), timeout=10)
        except Exception:
            pass
    _kc_del()
    _state.update(access=None, exp=0, email=None)


# ---------------------------------------------------------------- OAuth (PKCE + loopback)

def auth_url(redirect, login_hint=None):
    c = client()
    if not c:
        raise NotConnected("once istemci JSON'unu yukle")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    st = secrets.token_urlsafe(24)
    _state["pending"] = {st: {"verifier": verifier, "redirect": redirect, "t": time.time()}}
    p = {"client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": SCOPE,
         "access_type": "offline", "prompt": "consent", "state": st, "code_challenge": challenge,
         "code_challenge_method": "S256"}
    if login_hint:
        p["login_hint"] = login_hint
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(p)


def _token_req(data):
    c = client()
    data = dict(data, client_id=c["client_id"], client_secret=c["client_secret"])
    req = urllib.request.Request(c.get("token_uri", "https://oauth2.googleapis.com/token"),
                                 data=urllib.parse.urlencode(data).encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Google token hatasi: {e.read().decode()[:300]}")


def finish_auth(state, code):
    p = _state["pending"].pop(state, None)
    if not p or time.time() - p["t"] > 900:
        raise PermissionError("gecersiz ya da suresi gecmis oturum (state)")
    tok = _token_req({"grant_type": "authorization_code", "code": code, "redirect_uri": p["redirect"],
                      "code_verifier": p["verifier"]})
    if not tok.get("refresh_token"):
        raise RuntimeError("Google refresh token vermedi; tekrar dene")
    _state.update(access=tok["access_token"], exp=time.time() + tok.get("expires_in", 3600) - 60)
    prof = call("GET", "/profile")
    _state["email"] = prof.get("emailAddress")
    _kc_set({"refresh_token": tok["refresh_token"], "email": _state["email"]})
    return _state["email"]


def _access():
    with _lock:
        if _state["access"] and time.time() < _state["exp"]:
            return _state["access"]
        kc = _kc_get()
        if not kc or not kc.get("refresh_token") or not client():
            raise NotConnected("Gmail bagli degil")
        tok = _token_req({"grant_type": "refresh_token", "refresh_token": kc["refresh_token"]})
        _state.update(access=tok["access_token"], exp=time.time() + tok.get("expires_in", 3600) - 60,
                      email=kc.get("email"))
        return _state["access"]


def call(method, path, params=None, body=None, raw=False, retry=True):
    url = API + path + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Authorization": f"Bearer {_access()}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            b = r.read()
            return b if raw else (json.loads(b) if b else {})
    except urllib.error.HTTPError as e:
        if e.code == 401 and retry:
            _state["access"] = None
            return call(method, path, params, body, raw, retry=False)
        msg = e.read().decode("utf-8", "replace")
        try:
            msg = json.loads(msg)["error"]["message"]
        except Exception:
            pass
        raise RuntimeError(f"Gmail {e.code}: {msg[:300]}")


# ---------------------------------------------------------------- okuma

def _hdr(headers, name):
    for h in headers or []:
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


def _remember(field):
    for name, addr in getaddresses([field or ""]):
        addr = addr.lower()
        if "@" in addr and not re.search(r"no-?reply|notifications?@|mailer-daemon", addr):
            c = _contacts.setdefault(addr, {"name": name, "n": 0})
            c["n"] += 1
            if name:
                c["name"] = name


def labels():
    ls = call("GET", "/labels").get("labels", [])
    want = {"INBOX", "STARRED", "IMPORTANT", "SENT", "DRAFT", "SPAM", "TRASH"}
    out = []
    for l in ls:
        if l["id"] in want or l.get("type") == "user":
            out.append({"id": l["id"], "name": l["name"], "type": l.get("type")})
    def det(lid):
        try:
            return call("GET", f"/labels/{urllib.parse.quote(lid)}")
        except Exception:
            return {}
    with ThreadPoolExecutor(8) as ex:
        for l, d in zip(out, ex.map(lambda x: det(x["id"]), out)):
            l["unread"] = d.get("threadsUnread", 0)
            l["total"] = d.get("threadsTotal", 0)
            if d.get("color"):
                l["color"] = d["color"].get("backgroundColor")
    return out


def _summ(t):
    msgs = t.get("messages", [])
    last = msgs[-1] if msgs else {}
    hd = last.get("payload", {}).get("headers", [])
    first_hd = msgs[0].get("payload", {}).get("headers", []) if msgs else []
    senders = []
    for m in msgs:
        f = _hdr(m.get("payload", {}).get("headers", []), "From")
        _remember(f)
        n = (parseaddr(f)[0] or parseaddr(f)[1].split("@")[0]).split(" ")[0]
        if n and n not in senders:
            senders.append(n)
    lab = set()
    for m in msgs:
        lab |= set(m.get("labelIds", []))
    return {"id": t["id"], "subject": _hdr(first_hd, "Subject") or "(konu yok)", "from": _hdr(hd, "From"),
            "senders": senders[-3:], "count": len(msgs), "snippet": last.get("snippet", ""),
            "date": int(last.get("internalDate", 0)) / 1000, "unread": "UNREAD" in lab,
            "starred": "STARRED" in lab, "important": "IMPORTANT" in lab, "inbox": "INBOX" in lab,
            "attach": any(p.get("filename") for m in msgs for p in m.get("payload", {}).get("parts", []) or [])}


def list_threads(label="INBOX", q="", page=None, n=30):
    params = {"maxResults": n}
    if label and label != "ALL":
        params["labelIds"] = label
    if q:
        params["q"] = q
    if page:
        params["pageToken"] = page
    if label in ("SPAM", "TRASH"):
        params["includeSpamTrash"] = "true"
    r = call("GET", "/threads", params)
    ids = [t["id"] for t in r.get("threads", [])]

    def get(tid):
        try:
            return _summ(call("GET", f"/threads/{tid}", {"format": "metadata",
                                                         "metadataHeaders": ["From", "Subject", "Date", "To"]}))
        except Exception:
            return None
    with ThreadPoolExecutor(10) as ex:
        items = [x for x in ex.map(get, ids) if x]
    return {"threads": items, "next": r.get("nextPageToken"), "estimate": r.get("resultSizeEstimate", 0)}


def _b64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _walk(part, out, msg_id):
    mt = part.get("mimeType", "")
    body = part.get("body", {})
    fn = part.get("filename")
    hdrs = {h["name"].lower(): h["value"] for h in part.get("headers", [])}
    if fn and body.get("attachmentId"):
        out["attachments"].append({"name": fn, "size": body.get("size", 0), "type": mt, "att": body["attachmentId"], "msg": msg_id,
                                   "cid": hdrs.get("content-id", "").strip("<>"), "inline": "inline" in hdrs.get("content-disposition", "")})
    elif mt == "text/calendar" and out.get("ics") is None and "attachment" not in hdrs.get("content-disposition", ""):
        if body.get("data"):
            out["ics"] = _b64(body["data"]).decode("utf-8", "replace")
        elif body.get("attachmentId"):
            out["ics_att"] = body["attachmentId"]
    elif mt == "text/html" and body.get("data") and out["html"] is None:
        out["html"] = _b64(body["data"]).decode("utf-8", "replace")
    elif mt == "text/plain" and body.get("data") and out["text"] is None:
        out["text"] = _b64(body["data"]).decode("utf-8", "replace")
    elif mt.startswith("image/") and body.get("data") and hdrs.get("content-id"):
        out["inline_data"][hdrs["content-id"].strip("<>")] = f"data:{mt};base64,{base64.b64encode(_b64(body['data'])).decode()}"
    for p in part.get("parts", []) or []:
        _walk(p, out, msg_id)


def get_thread(tid, mark_read=True):
    t = call("GET", f"/threads/{tid}", {"format": "full"})
    msgs = []
    for m in t.get("messages", []):
        hd = m.get("payload", {}).get("headers", [])
        out = {"html": None, "text": None, "attachments": [], "inline_data": {}}
        _walk(m.get("payload", {}), out, m["id"])
        invite_info = _invite(m["id"], out)
        # cid: gorselleri (kucukse) gom
        if out["html"]:
            budget = 3_000_000
            for a in out["attachments"]:
                if a["cid"] and f"cid:{a['cid']}" in out["html"] and a["size"] < budget:
                    try:
                        data = _b64(call("GET", f"/messages/{m['id']}/attachments/{a['att']}")["data"])
                        budget -= len(data)
                        out["inline_data"][a["cid"]] = f"data:{a['type']};base64,{base64.b64encode(data).decode()}"
                    except Exception:
                        pass
            for cid, uri in out["inline_data"].items():
                out["html"] = out["html"].replace(f"cid:{cid}", uri)
        for f in ("From", "To", "Cc"):
            _remember(_hdr(hd, f))
        msgs.append({"id": m["id"], "from": _hdr(hd, "From"), "to": _hdr(hd, "To"), "cc": _hdr(hd, "Cc"),
                     "replyTo": _hdr(hd, "Reply-To"), "subject": _hdr(hd, "Subject"), "date": int(m.get("internalDate", 0)) / 1000,
                     "msgid": _hdr(hd, "Message-ID"), "references": _hdr(hd, "References"),
                     "labels": m.get("labelIds", []), "snippet": m.get("snippet", ""),
                     "html": out["html"] if out["html"] and len(out["html"]) < 2_500_000 else None,
                     "text": (out["text"] or "")[:400_000] or None,
                     "attachments": [a for a in out["attachments"] if not (a["cid"] and a["cid"] in out["inline_data"])],
                     "invite": invite_info})
    unread = any("UNREAD" in m["labels"] for m in msgs)
    if mark_read and unread:
        try:
            call("POST", f"/threads/{tid}/modify", body={"removeLabelIds": ["UNREAD"]})
        except Exception:
            pass
    return {"id": tid, "messages": msgs, "subject": msgs[0]["subject"] if msgs else "", "me": _state.get("email")}


def _ics_of(msg_id, out):
    if out.get("ics") is None and out.get("ics_att"):
        try:
            out["ics"] = attachment_bytes(msg_id, out["ics_att"]).decode("utf-8", "replace")
        except Exception:
            out["ics"] = None
    return out.get("ics")


def _invite(msg_id, out):
    ics = _ics_of(msg_id, out)
    if not ics:
        return None
    try:
        import invite
        return invite.for_me(ics, [_state.get("email") or ""])
    except Exception:
        return None


def rsvp(msg_id, answer):
    """Davete katilim yaniti: duzenleyene text/calendar; method=REPLY parcali e-posta. Arayuz once onay alir."""
    import invite
    m = call("GET", f"/messages/{msg_id}", {"format": "full"})
    out = {"html": None, "text": None, "attachments": [], "inline_data": {}}
    _walk(m.get("payload", {}), out, msg_id)
    ics = _ics_of(msg_id, out)
    me = _state.get("email") or (_kc_get() or {}).get("email") or ""
    info = invite.for_me(ics, [me]) if ics else None
    if not info:
        raise ValueError("Bu e-postada yanıtlanabilir bir davet yok")
    text, ev = invite.reply(ics, info["attendee"] or me, answer)
    lang = (D.load_settings().get("lang") or "tr")[:2]
    msg = EmailMessage()
    msg["From"], msg["To"] = me, ev["organizer"]
    msg["Subject"] = invite.subject(answer, ev, lang)
    msg["Message-ID"] = make_msgid(domain=(me or "daypad.local").split("@")[-1])
    msg.set_content(invite.body(answer, "", lang))
    msg.add_alternative(text, subtype="calendar", params={"method": "REPLY"})
    msg.add_attachment(text.encode("utf-8"), maintype="application", subtype="ics", filename="invite.ics")
    call("POST", "/messages/send", body={"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode(), "threadId": m.get("threadId")})
    return {"ok": True, "to": ev["organizer"], "answer": answer}


def attachment_bytes(msg_id, att_id):
    return _b64(call("GET", f"/messages/{msg_id}/attachments/{att_id}")["data"])


# ---------------------------------------------------------------- yazma

ACTIONS = {"read": {"removeLabelIds": ["UNREAD"]}, "unread": {"addLabelIds": ["UNREAD"]},
           "star": {"addLabelIds": ["STARRED"]}, "unstar": {"removeLabelIds": ["STARRED"]},
           "archive": {"removeLabelIds": ["INBOX"]}, "inbox": {"addLabelIds": ["INBOX"]},
           "important": {"addLabelIds": ["IMPORTANT"]}, "notimportant": {"removeLabelIds": ["IMPORTANT"]},
           "spam": {"addLabelIds": ["SPAM"], "removeLabelIds": ["INBOX"]}, "notspam": {"removeLabelIds": ["SPAM"], "addLabelIds": ["INBOX"]}}


def thread_action(tid, act, label=None):
    if act == "trash":
        return call("POST", f"/threads/{tid}/trash")
    if act == "untrash":
        return call("POST", f"/threads/{tid}/untrash")
    if act in ("label", "unlabel") and label:
        return call("POST", f"/threads/{tid}/modify", body={("addLabelIds" if act == "label" else "removeLabelIds"): [label]})
    if act not in ACTIONS:
        raise ValueError("bilinmeyen islem")
    return call("POST", f"/threads/{tid}/modify", body=ACTIONS[act])


def _html_body(text, quote_html=None, sig=""):
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    link = lambda s: re.sub(r"(https?://[^\s<]+)", r'<a href="\1">\1</a>', s)
    h = "<div>" + link(esc(text)).replace("\n", "<br>") + "</div>"
    if sig:
        h += "<br><div>--<br>" + link(esc(sig)).replace("\n", "<br>") + "</div>"
    if quote_html:
        h += quote_html
    return f'<div dir="ltr" style="font-family:Arial,Helvetica,sans-serif;font-size:14px">{h}</div>'


def build_raw(b, me):
    msg = EmailMessage()
    msg["From"] = formataddr((b.get("fromName") or "", me)) if me else ""
    for k, f in (("to", "To"), ("cc", "Cc"), ("bcc", "Bcc")):
        xs = [x.strip() for x in b.get(k) or [] if x.strip()]
        bad = [x for x in xs if not re.match(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$", parseaddr(x)[1] or "")]
        if bad:
            raise ValueError(f"gecersiz adres: {bad[0]}")
        if xs:
            msg[f] = ", ".join(xs)
    msg["Subject"] = b.get("subject", "")
    msg["Message-ID"] = make_msgid(domain=(me or "duzen.local").split("@")[-1])
    if b.get("inReplyTo"):
        msg["In-Reply-To"] = b["inReplyTo"]
        msg["References"] = ((b.get("references") or "") + " " + b["inReplyTo"]).strip()
    text = b.get("body", "")
    sig = b.get("signature", "")
    qt = b.get("quoteText") or ""
    msg.set_content(text + (f"\n\n--\n{sig}" if sig else "") + (f"\n\n{qt}" if qt else ""))
    msg.add_alternative(_html_body(text, b.get("quoteHtml"), sig), subtype="html")
    import mimetypes
    from mailclient import UPLOADS
    for p in b.get("attachments") or []:
        rp = os.path.realpath(p)
        if not rp.startswith(str(UPLOADS.resolve()) + "/") or not os.path.exists(rp):
            raise PermissionError("gecersiz ek")
        ctype = mimetypes.guess_type(rp)[0] or "application/octet-stream"
        mt, st = ctype.split("/", 1)
        msg.add_attachment(Path(rp).read_bytes(), maintype=mt, subtype=st, filename=os.path.basename(rp))
    for fa in b.get("forwardAttachments") or []:  # iletilen e-postanin ekleri
        data = attachment_bytes(fa["msg"], fa["att"])
        mt, st = (fa.get("type") or "application/octet-stream").split("/", 1)
        msg.add_attachment(data, maintype=mt, subtype=st, filename=fa.get("name") or "ek")
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


def send(b, draft=False):
    me = _state.get("email") or (_kc_get() or {}).get("email")
    if not draft and not any((b.get(k) or []) for k in ("to", "cc", "bcc")):
        raise ValueError("alici yok")
    raw = build_raw(b, me)
    body = {"raw": raw}
    if b.get("threadId"):
        body["threadId"] = b["threadId"]
    r = call("POST", "/drafts", body={"message": body}) if draft else call("POST", "/messages/send", body=body)
    for k in ("to", "cc", "bcc"):
        for x in b.get(k) or []:
            _remember(x)
    for p in b.get("attachments") or []:  # gecici yukleme kopyalari
        try:
            os.unlink(p)
            os.rmdir(os.path.dirname(p))
        except OSError:
            pass
    return {"ok": True, "id": r.get("id"), "draft": draft}


def contacts(q="", limit=8):
    q = (q or "").lower()
    xs = [{"addr": a, "name": c["name"], "n": c["n"]} for a, c in _contacts.items() if q in a or q in c["name"].lower()]
    return sorted(xs, key=lambda x: -x["n"])[:limit]


def inbox_brief(n=15):
    """Ana sayfa / popover icin kisa ozet (Mail.app formatina yakin)."""
    lst = list_threads("INBOX", n=n)
    inbox = call("GET", "/labels/INBOX")
    msgs = [{"id": t["id"], "thread": t["id"], "subject": t["subject"], "sender": t["from"], "date":
             time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t["date"])), "read": not t["unread"], "snippet": t["snippet"],
             "count": t["count"]} for t in lst["threads"]]
    return {"state": "ok", "source": "gmail", "unread": inbox.get("threadsUnread", 0), "messages": msgs,
            "accounts": [{"name": "Gmail", "emails": [_state.get("email")]}]}
