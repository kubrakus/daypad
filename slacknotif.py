"""Slack — API/izin gerektirmeden: macOS Bildirim Merkezi'ndeki Slack bildirimleri (Tam Disk Erişimi ile, SALT OKUNUR).

- Bildirim kimliği '<kanal>_<ts>' -> slack://channel?team=T…&id=<kanal> ile ilgili konuşma Slack'te açılır.
- Workspace kimliği Slack'in yerel root-state.json dosyasından (sadece id/ad/alan) okunur; mesaj verisine dokunulmaz.
- Bildirim Merkezi'nden temizlenen (Slack'te okunan) bildirimler burada da kaybolur -> 'bekleyenler'.
"""
import datetime as dt
import json
import os
import plistlib
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

WIN = sys.platform == "win32"
# Windows: Bildirim veritabani (kullanicinin kendi dosyasi, yalnizca okunur)
WIN_DB = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Notifications" / "wpndatabase.db"
WIN_EPOCH = 11644473600  # FILETIME (1601) -> Unix

NC_DB = Path.home() / "Library" / "Group Containers" / "group.com.apple.usernoted" / "db2" / "db"
SLACK_IDS = ("com.tinyspeck.slackmacgap",)
ROOTS = [Path(os.environ.get("APPDATA", str(Path.home()))) / "Slack" / "storage" / "root-state.json",
         Path.home() / "Library" / "Application Support" / "Slack" / "storage" / "root-state.json",
         Path.home() / "Library" / "Containers" / "com.tinyspeck.slackmacgap" / "Data" / "Library" / "Application Support" / "Slack" / "storage" / "root-state.json"]
MAC_EPOCH = dt.datetime(2001, 1, 1, tzinfo=dt.timezone.utc).timestamp()
_ws = {"t": 0, "v": None}


def workspace():
    if _ws["v"] and time.time() - _ws["t"] < 3600:
        return _ws["v"]
    v = None
    for p in ROOTS:
        try:
            d = json.loads(p.read_text())
            teams = d.get("workspaces") or d.get("teams") or {}
            for tid, t in (teams.items() if isinstance(teams, dict) else []):
                t = t if isinstance(t, dict) else {}
                v = {"id": tid, "name": t.get("name") or t.get("team_name") or "", "domain": t.get("domain") or ""}
                break
        except (OSError, ValueError):
            continue
        if v:
            break
    _ws.update(t=time.time(), v=v)
    return v


def deeplink(channel, ts=None):
    ws = workspace()
    if not ws or not channel:
        return "slack://open"
    return f"slack://channel?team={ws['id']}&id={channel}"


def web_to_deeplink(url):
    """https://<alan>.slack.com/archives/C123[/p…] -> slack://channel?team=…&id=C123"""
    m = re.search(r"/archives/([CDG][A-Z0-9]+)", url or "")
    return deeplink(m.group(1)) if m else None


def _win_conn():
    """Windows bildirim veritabani acikken kilitli olabilir: once salt-okunur dene, olmazsa gecici kopyadan oku."""
    try:
        c = sqlite3.connect(f"file:{WIN_DB}?mode=ro", uri=True, timeout=3)
        c.execute("select count(*) from Notification").fetchone()
        return c
    except sqlite3.Error:
        tmp = Path(tempfile.mkdtemp(prefix="daypad-wpn-"))
        for suf in ("", "-wal", "-shm"):
            src = Path(str(WIN_DB) + suf)
            if src.exists():
                shutil.copy2(src, tmp / (WIN_DB.name + suf))
        return sqlite3.connect(f"file:{tmp / WIN_DB.name}?mode=ro", uri=True)


def _win_recent(hours, limit):
    import xml.etree.ElementTree as ET
    c = _win_conn()
    since = int((time.time() - hours * 3600 + WIN_EPOCH) * 10_000_000)
    rows = c.execute("""SELECT n.Id, n.Payload, n.ArrivalTime FROM Notification n JOIN NotificationHandler h ON h.RecordId=n.HandlerId
                        WHERE lower(h.PrimaryId) LIKE '%slack%' AND n.ArrivalTime > ? ORDER BY n.ArrivalTime DESC LIMIT ?""",
                     (since, limit)).fetchall()
    for nid, payload, arrival in rows:
        try:
            root = ET.fromstring(payload if isinstance(payload, str) else payload.decode("utf-8", "replace"))
        except ET.ParseError:
            continue
        texts = [t.text or "" for t in root.iter("text")]
        launch = root.get("launch") or ""
        yield {"id": str(nid), "title": texts[0] if texts else "", "body": "\n".join(texts[1:]),
               "date": arrival / 10_000_000 - WIN_EPOCH, "link": launch if launch.startswith("slack://") else ""}


def status():
    if WIN:
        try:
            if not WIN_DB.exists():
                return {"ok": False, "reason": "nodata"}
            _win_conn().close()
            return {"ok": True, "workspace": workspace()}
        except Exception as e:
            return {"ok": False, "reason": "nodata", "error": str(e)[:160]}
    try:
        c = sqlite3.connect(f"file:{NC_DB}?mode=ro", uri=True, timeout=3)
        c.execute("select count(*) from record").fetchone()
        return {"ok": True, "workspace": workspace()}
    except sqlite3.Error as e:
        return {"ok": False, "reason": "fda" if "authoriz" in str(e).lower() or "unable" in str(e).lower() else "nodata", "error": str(e)[:160]}


def _parse_title(title):
    """'New message in #kanal' / 'New message from Kişi' / 'New message in Ali, Halil' (+ Türkçe varyantlar)."""
    m = re.match(r"^(?:New message|Yeni mesaj)\s+(in|from|içinde|kimden)\s+(.+)$", title or "", re.I)
    if not m:
        return ("channel" if (title or "").startswith("#") else "dm"), title or "Slack"
    where, who = m.group(1).lower(), m.group(2).strip()
    if where in ("from", "kimden"):
        return "dm", who
    return ("channel" if who.startswith("#") else "group"), who


def recent(hours=48, limit=80, me=()):
    if WIN:
        mine = [m.lower() for m in me if m]
        out = []
        for r in _win_recent(hours, limit):
            kind, conv = _parse_title(r["title"])
            if kind in ("channel", "group") and any("@" + n in r["body"].lower() for n in mine):
                kind = "mention"
            out.append({"id": r["id"], "conv": conv, "title": conv, "body": r["body"][:400], "ts": "", "date": r["date"],
                        "kind": "dm" if kind == "group" else kind, "group": kind == "group",
                        "link": r["link"] or "slack://open", "pinnable": conv.startswith("#")})
        return out
    c = sqlite3.connect(f"file:{NC_DB}?mode=ro", uri=True, timeout=3)
    ph = ",".join("?" * len(SLACK_IDS))
    since = time.time() - hours * 3600 - MAC_EPOCH
    rows = c.execute(f"""SELECT r.data, r.delivered_date FROM record r JOIN app a ON a.app_id=r.app_id
                         WHERE a.identifier IN ({ph}) AND r.delivered_date > ? ORDER BY r.delivered_date DESC LIMIT ?""",
                     (*SLACK_IDS, since, limit)).fetchall()
    ws = workspace() or {}
    mine = [m.lower() for m in me if m]
    out = []
    for data, delivered in rows:
        try:
            q = plistlib.loads(data).get("req", {})
        except Exception:
            continue
        iden = q.get("iden", "")
        team, _, ts = iden.partition("_")  # bildirim kimligi: <workspace>_<ts> (kanal kimligi yok)
        kind, conv = _parse_title(q.get("titl", ""))
        body = q.get("body", "") or ""
        if kind in ("channel", "group") and any("@" + n in body.lower() for n in mine):
            kind = "mention"
        tid = team if team.startswith("T") else ws.get("id", "")
        if conv.startswith("#") and tid:
            link = f"https://slack.com/app_redirect?team={tid}&channel={conv[1:]}"
        else:
            link = f"slack://open?team={tid}" if tid else "slack://open"
        out.append({"id": iden, "conv": conv, "title": conv, "body": body[:400], "ts": ts,
                    "date": (delivered or 0) + MAC_EPOCH, "kind": "dm" if kind == "group" else kind,
                    "group": kind == "group", "link": link, "pinnable": conv.startswith("#")})
    return out


def summary():
    try:
        xs = recent(hours=16)
    except sqlite3.Error:
        return {"ok": False}
    chans = {}
    for x in xs:
        chans.setdefault(x["conv"], x)
    return {"ok": True, "total": len(xs), "dm": sum(1 for x in xs if x["kind"] == "dm"),
            "conversations": len(chans), "items": xs}
