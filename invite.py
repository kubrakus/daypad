"""Takvim davetleri (iCalendar / iTIP, RFC 5545-5546-6047) — e-postadaki daveti okur, katilim yanitini uretir.

Davet e-postasindaki text/calendar (METHOD:REQUEST) parcasi okunur. Yanit, duzenleyene giden bir e-postadir:
icinde METHOD:REPLY olan bir .ics vardir; Google Takvim, Outlook ve Apple Takvim bunu katilim cevabi olarak isler.
Ek paket yok.
"""
import re
import time

ANSWERS = {"accept": "ACCEPTED", "tentative": "TENTATIVE", "decline": "DECLINED"}
SUBJ = {"tr": {"accept": "Kabul edildi", "tentative": "Belki", "decline": "Reddedildi"},
        "en": {"accept": "Accepted", "tentative": "Tentative", "decline": "Declined"}}
BODY = {"tr": {"accept": "{n} bu daveti kabul etti.", "tentative": "{n} bu davete belki katılacak.",
               "decline": "{n} bu daveti reddetti."},
        "en": {"accept": "{n} has accepted this invitation.", "tentative": "{n} has tentatively accepted this invitation.",
               "decline": "{n} has declined this invitation."}}


def _unfold(text):
    return re.sub(r"\r?\n[ \t]", "", text.replace("\r\n", "\n")).split("\n")


def _split(line):
    """'NAME;P1=a;P2="b;c":deger' -> (NAME, {P1: a, P2: b;c}, deger)"""
    i, q = 0, False
    while i < len(line):
        ch = line[i]
        if ch == '"':
            q = not q
        elif ch == ":" and not q:
            break
        i += 1
    head, val = line[:i], line[i + 1:]
    parts, cur, q = [], "", False
    for ch in head:
        if ch == '"':
            q = not q
        if ch == ";" and not q:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    params = {}
    for p in parts[1:]:
        k, _, v = p.partition("=")
        params[k.upper()] = v.strip('"')
    return parts[0].upper(), params, val


def _unesc(v):
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _mail(v):
    return re.sub(r"(?i)^mailto:", "", v or "").strip().lower()


def _when(params, val):
    """DTSTART degerini okunur ISO'ya cevirir (saat dilimi adiyla)."""
    m = re.match(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})(Z)?)?", val or "")
    if not m:
        return {"raw": val}
    y, mo, d, hh, mi, ss, z = m.groups()
    if hh is None:
        return {"date": f"{y}-{mo}-{d}", "allday": True}
    iso = f"{y}-{mo}-{d}T{hh}:{mi}:{ss}" + ("Z" if z else "")
    return {"iso": iso, "tz": params.get("TZID", "UTC" if z else "")}


def parse(text):
    """Ilk VEVENT'i ve takvim yontemini dondurur; davet degilse None."""
    if not text or "BEGIN:VEVENT" not in text:
        return None
    lines = _unfold(text)
    method, ev, in_ev, depth = "", {"attendees": []}, False, 0
    for ln in lines:
        if not ln:
            continue
        name, params, val = _split(ln)
        if name == "METHOD" and not in_ev:
            method = val.strip().upper()
        elif name == "BEGIN" and val.strip() == "VEVENT":
            if ev.get("uid"):
                break  # yalnizca ilk etkinlik
            in_ev = True
        elif name == "END" and val.strip() == "VEVENT":
            in_ev = False
        elif in_ev and name == "BEGIN":
            depth += 1  # VALARM vb. alt bilesenler
        elif in_ev and name == "END":
            depth -= 1
        elif in_ev and depth == 0:
            if name == "UID":
                ev["uid"] = val
            elif name == "SUMMARY":
                ev["summary"] = _unesc(val)
            elif name == "LOCATION":
                ev["location"] = _unesc(val)
            elif name == "DTSTART":
                ev["start"] = _when(params, val)
            elif name == "DTEND":
                ev["end"] = _when(params, val)
            elif name == "SEQUENCE":
                ev["sequence"] = val.strip()
            elif name == "RECURRENCE-ID":
                ev["recurrence"] = True
            elif name == "RRULE":
                ev["rrule"] = True
            elif name == "STATUS":
                ev["status"] = val.strip().upper()
            elif name == "ORGANIZER":
                ev["organizer"] = _mail(val)
                ev["organizer_name"] = params.get("CN", "")
            elif name == "ATTENDEE":
                ev["attendees"].append({"email": _mail(val), "name": params.get("CN", ""),
                                        "partstat": params.get("PARTSTAT", "NEEDS-ACTION").upper()})
    if not ev.get("uid"):
        return None
    ev["method"] = method or "REQUEST"
    return ev


def for_me(text, my_emails):
    """Arayuze gidecek ozet: yalnizca bana gelmis, cevaplanabilir davetler (REQUEST)."""
    ev = parse(text)
    if not ev or ev["method"] != "REQUEST" or ev.get("status") == "CANCELLED" or not ev.get("organizer"):
        return None
    mine = {e.lower() for e in my_emails if e}
    if ev["organizer"] in mine:
        return None  # kendi davetim
    me = next((a for a in ev["attendees"] if a["email"] in mine), None)
    return {"summary": ev.get("summary", ""), "start": ev.get("start"), "end": ev.get("end"), "location": ev.get("location", ""),
            "organizer": ev["organizer"], "organizer_name": ev.get("organizer_name", ""), "partstat": me["partstat"] if me else "",
            "attendee": me["email"] if me else "", "count": len(ev["attendees"]), "recurring": bool(ev.get("rrule"))}


def _fold(line):
    b = line.encode("utf-8")
    if len(b) <= 75:
        return line
    out, cur = [], b""
    for ch in line:
        e = ch.encode("utf-8")
        if len(cur) + len(e) > (75 if not out else 74):
            out.append(cur.decode("utf-8"))
            cur = b""
        cur += e
    out.append(cur.decode("utf-8"))
    return "\r\n ".join(out)


def reply(text, me, answer, my_name=""):
    """Davetin ICS metninden METHOD:REPLY .ics uretir. Orijinal satirlar (saat dilimi, UID, SEQUENCE) aynen korunur."""
    if answer not in ANSWERS:
        raise ValueError("geçersiz yanıt")
    ev = parse(text)
    if not ev or ev["method"] != "REQUEST":
        raise ValueError("Bu e-postada yanıtlanabilir bir davet yok")
    lines = _unfold(text)
    keep_ev = ("UID", "SEQUENCE", "DTSTART", "DTEND", "DURATION", "RECURRENCE-ID", "SUMMARY", "ORGANIZER", "LOCATION", "RRULE")
    out = ["BEGIN:VCALENDAR", "PRODID:-//Daypad//Daypad//EN", "VERSION:2.0", "CALSCALE:GREGORIAN", "METHOD:REPLY"]
    in_tz = in_ev = False
    depth, first_done = 0, False
    att = next((a for a in ev["attendees"] if a["email"] == me.lower()), None)
    for ln in lines:
        if not ln:
            continue
        name, params, val = _split(ln)
        if name == "BEGIN" and val.strip() == "VTIMEZONE":
            in_tz = True
        if in_tz:
            out.append(ln)
            if name == "END" and val.strip() == "VTIMEZONE":
                in_tz = False
            continue
        if name == "BEGIN" and val.strip() == "VEVENT":
            if first_done:
                break
            in_ev = True
            out.append("BEGIN:VEVENT")
            continue
        if name == "END" and val.strip() == "VEVENT" and in_ev:
            cn = (att or {}).get("name") or my_name
            p = f"ATTENDEE;PARTSTAT={ANSWERS[answer]}" + (f';CN="{cn}"' if cn else "") + f":mailto:{(att or {}).get('email') or me}"
            out += [p, "DTSTAMP:" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), "END:VEVENT"]
            in_ev, first_done = False, True
            continue
        if in_ev:
            if name in ("BEGIN",):
                depth += 1
            elif name == "END":
                depth -= 1
            elif depth == 0 and name in keep_ev:
                out.append(ln)
    out.append("END:VCALENDAR")
    return "\r\n".join(_fold(x) for x in out) + "\r\n", ev


def subject(answer, ev, lang="tr"):
    lang = lang if lang in SUBJ else "en"
    return f"{SUBJ[lang][answer]}: {ev.get('summary') or ''}".strip()


def body(answer, name, lang="tr"):
    lang = lang if lang in BODY else "en"
    return BODY[lang][answer].format(n=name or ("Katılımcı" if lang == "tr" else "The attendee"))
