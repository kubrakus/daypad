"""Haftalık özet verisi — yalnızca okur. Taslağı yapay zekâ yazar, kaydetme/gönderme kullanıcı onayıyla UI'da olur."""
import datetime as dt
import time

import pim
import todos as TD


def week_start(now=None):
    now = now or dt.datetime.now()
    d = (now - dt.timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return d.timestamp()


def collect():
    since = week_start()
    items = TD.get()["items"]
    done = [x["text"] for x in items if x.get("done") and (x.get("doneAt") or 0) >= since]
    open_ = [x["text"] for x in items if not x.get("done")]
    sent = []
    try:
        import maildb as X
        r = X.list_threads("SENT", "", 0, 60, False)
        sent = [t["subject"] for t in r.get("threads", []) if t["date"] >= since and t.get("subject")
                and not t["subject"].lower().startswith(("test", "deneme"))]
    except Exception:
        pass
    meets = pim.meetings_since(since)
    out = {"since": since, "done": done, "open": open_[:15],
           "sent": sent[:25], "meetings": [{"title": m["title"], "start": m["start"]} for m in meets][:40]}
    return out
