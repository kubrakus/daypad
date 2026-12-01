"""Takvim aboneligi (.ics) — Google Takvim, Outlook, iCloud'un verdigi gizli takvim adresinden toplantilar.

Apple Takvim olmayan platformlarda (Windows/Linux) kullanilir. Yalnizca okur.
Gizli takvim adresleri parola gibidir (adresi bilen takvimi gorur): ayar dosyasinda degil,
Anahtar Zinciri / Windows Kimlik Bilgisi Yoneticisi'nde saklanir.

Cikti pim.calendar() ile ayni bicimde: {"events":[{id,title,start,end,allDay,calendar,location,meet,status}], "calendars":[...]}
Desteklenen tekrarlar: DAILY / WEEKLY (BYDAY) / MONTHLY / YEARLY, INTERVAL, COUNT, UNTIL, EXDATE, RECURRENCE-ID.
"""
import datetime as dt
import json
import re
import threading
import time
import urllib.parse
import urllib.request

SECRET = ("Daypad Calendar", "ics")
_cache = {"t": 0, "data": None, "key": None}
_lock = threading.Lock()
MEET_RX = re.compile(r"https://(?:meet\.google\.com/[a-z\-]+|[\w.-]*zoom\.us/j/\S+|teams\.microsoft\.com/l/meetup-join/\S+|"
                     r"teams\.live\.com/meet/\S+)", re.I)
DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


# ---------------------------------------------------------------- abonelik adresleri (gizli)

def _host():
    import host
    return host


def urls():
    try:
        return json.loads(_host().secret_get(*SECRET) or "[]")
    except ValueError:
        return []


def _save(lst):
    if lst:
        _host().secret_set(*SECRET, json.dumps(lst), label="Daypad takvim abonelikleri")
    else:
        _host().secret_delete(*SECRET)
    _cache["t"] = 0


def normalize(url):
    url = (url or "").strip()
    if url.lower().startswith("webcal://"):
        url = "https://" + url[9:]
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" or not u.hostname:
        raise ValueError("Takvim adresi https:// (ya da webcal://) ile başlamalı")
    return url


def add(url):
    url = normalize(url)
    lst = urls()
    if url not in lst:
        lst.append(url)
        _save(lst)
    return masked()


def remove(i):
    lst = urls()
    if 0 <= i < len(lst):
        lst.pop(i)
        _save(lst)
    return masked()


def masked():
    """Arayuze adresin kendisi degil, yalnizca hangi servis oldugu gider."""
    out = []
    for u in urls():
        p = urllib.parse.urlparse(u)
        out.append({"host": p.hostname, "hint": "…" + p.path[-6:] if len(p.path) > 6 else ""})
    return out


# ---------------------------------------------------------------- ICS ayristirma

def _lines(text):
    out = []
    for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if ln.startswith((" ", "\t")) and out:
            out[-1] += ln[1:]  # satir devami (folding)
        else:
            out.append(ln)
    return out


def _unescape(v):
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _tz(name):
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        return None  # Windows saat dilimi adi vb.: yerel saat kabul edilir


def _parse_dt(value, params):
    """(datetime-aware, allDay)"""
    v = value.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", v):
        d = dt.datetime.strptime(v[:8], "%Y%m%d")
        return d.astimezone(), True  # yerel gece yarisi
    d = dt.datetime.strptime(v[:15], "%Y%m%dT%H%M%S")
    if v.endswith("Z"):
        return d.replace(tzinfo=dt.timezone.utc), False
    tz = _tz(params.get("TZID"))
    return (d.replace(tzinfo=tz) if tz else d.astimezone()), False


def _prop(line):
    head, _, value = line.partition(":")
    name, *ps = head.split(";")
    params = {}
    for p in ps:
        k, _, v = p.partition("=")
        params[k.upper()] = v.strip('"')
    return name.upper(), params, value


def parse(text, calname=""):
    events, cur, depth = [], None, 0
    for ln in _lines(text):
        if ln == "BEGIN:VEVENT":
            cur, depth = {"exdates": set()}, 1
            continue
        if ln.startswith("BEGIN:") and cur is not None:
            depth += 1  # VALARM vb.
            continue
        if ln.startswith("END:") and cur is not None:
            depth -= 1
            if ln == "END:VEVENT" and depth == 0:
                events.append(cur)
                cur = None
            continue
        if cur is None or depth != 1:
            if ln.startswith("X-WR-CALNAME:") and not calname:
                calname = _unescape(ln.split(":", 1)[1])
            continue
        name, params, value = _prop(ln)
        if name in ("DTSTART", "DTEND", "RECURRENCE-ID"):
            cur[name], cur[name + "_all"] = _parse_dt(value, params)
        elif name == "EXDATE":
            for v in value.split(","):
                cur["exdates"].add(_parse_dt(v, params)[0].replace(microsecond=0))
        elif name == "DURATION":
            m = re.fullmatch(r"P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value.strip())
            if m:
                w, d, h, mi, s = (int(x or 0) for x in m.groups())
                cur["DURATION"] = dt.timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)
        elif name in ("SUMMARY", "LOCATION", "DESCRIPTION", "UID", "STATUS", "RRULE", "URL"):
            cur[name] = _unescape(value)
    return events, calname


def _occurrences(ev, start, end):
    s0 = ev.get("DTSTART")
    if not s0:
        return []
    dur = (ev["DTEND"] - s0) if ev.get("DTEND") else ev.get("DURATION") or (dt.timedelta(days=1) if ev.get("DTSTART_all") else dt.timedelta(hours=1))
    rr = ev.get("RRULE")
    if not rr:
        return [(s0, s0 + dur)] if s0 < end and s0 + dur > start else []
    r = dict(p.split("=", 1) for p in rr.split(";") if "=" in p)
    freq, step = r.get("FREQ"), int(r.get("INTERVAL", 1))
    count = int(r["COUNT"]) if "COUNT" in r else None
    until = _parse_dt(r["UNTIL"], {})[0] if "UNTIL" in r else None
    byday = [DAYS[d[-2:]] for d in r.get("BYDAY", "").split(",") if d[-2:] in DAYS]
    out, n, cur, guard = [], 0, s0, 0
    while guard < 5000:
        guard += 1
        cands = [cur]
        if freq == "WEEKLY" and byday:
            wk = cur - dt.timedelta(days=cur.weekday())
            cands = sorted(wk + dt.timedelta(days=d) for d in byday)
            cands = [c for c in cands if c >= s0]
        for c in cands:
            if until and c > until or count is not None and n >= count:
                return out
            n += 1
            if c.replace(microsecond=0) not in ev["exdates"] and c < end and c + dur > start:
                out.append((c, c + dur))
        if cur > end:
            break
        if freq == "DAILY":
            cur += dt.timedelta(days=step)
        elif freq == "WEEKLY":
            cur += dt.timedelta(weeks=step)
        elif freq == "MONTHLY":
            m = cur.month - 1 + step
            try:
                cur = cur.replace(year=cur.year + m // 12, month=m % 12 + 1)
            except ValueError:  # 31 -> kisa ay: o ayi atla
                cur = cur.replace(day=1, year=cur.year + m // 12, month=m % 12 + 1)
        elif freq == "YEARLY":
            cur = cur.replace(year=cur.year + step)
        else:
            break
    return out


def events_from(text, calname, start, end):
    evs, calname = parse(text, calname)
    overrides = {(e.get("UID"), e["RECURRENCE-ID"].replace(microsecond=0)): e for e in evs if e.get("RECURRENCE-ID")}
    out = []
    for e in evs:
        if e.get("RECURRENCE-ID"):
            occ = _occurrences(dict(e, RRULE=None), start, end)
        else:
            occ = [(a, b) for a, b in _occurrences(e, start, end) if (e.get("UID"), a.replace(microsecond=0)) not in overrides]
        for a, b in occ:
            text_all = " ".join(e.get(k, "") for k in ("LOCATION", "DESCRIPTION", "URL"))
            m = MEET_RX.search(text_all)
            status = (e.get("STATUS") or "").upper()
            out.append({"id": f"{e.get('UID', '')}|{a.isoformat()}", "title": e.get("SUMMARY") or "(başlıksız)",
                        "start": a.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                        "end": b.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
                        "allDay": bool(e.get("DTSTART_all")), "calendar": calname, "location": e.get("LOCATION", ""),
                        "meet": m.group(0).rstrip(">)\"'") if m else "", "status": "declined" if status == "CANCELLED" else "accepted"})
    return out


def calendar(days=7, force=False):
    with _lock:
        lst = urls()
        key = tuple(lst)
        if not force and _cache["data"] is not None and _cache["key"] == key and time.time() - _cache["t"] < 300:
            return _cache["data"]
        if not lst:
            return {"events": [], "calendars": [], "setup": True}
        now = dt.datetime.now().astimezone()
        start, end = now - dt.timedelta(days=1), now + dt.timedelta(days=days)
        events, cals, errors = [], [], []
        for u in lst:
            try:
                req = urllib.request.Request(u, headers={"User-Agent": "Daypad"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    text = r.read().decode("utf-8", "replace")
                evs = events_from(text, "", start, end)
                events += evs
                cals.append(next((e["calendar"] for e in evs if e["calendar"]), urllib.parse.urlparse(u).hostname))
            except Exception as e:
                errors.append(f"{urllib.parse.urlparse(u).hostname}: {str(e)[:80]}")
        events.sort(key=lambda e: e["start"])
        data = {"events": events, "calendars": cals}
        if errors:
            data["error"] = "; ".join(errors)
        _cache.update(t=time.time(), data=data, key=key)
        return data
