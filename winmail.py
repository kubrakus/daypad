"""Windows: Outlook (klasik masaustu surumu) gelen kutusu — yalnizca okur.

Outlook'un COM arayuzu kullanilir (pywin32). "Yeni Outlook" bu arayuzu desteklemez; o durumda posta eklentisi
kurulumda onerilmez. Daypad Outlook'ta hicbir seyi degistirmez: listeler, mesaja tiklayinca Outlook'ta acar.
Cikti /api/mail bicimindedir: {state, source, unread, messages:[{id, subject, sender, date, read, snippet}], accounts}
"""
import sys
import time


def available():
    """Klasik Outlook kurulu mu (COM sinifi kayitli mi)? Outlook'u baslatmadan kontrol eder."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Outlook.Application\CLSID"):
            pass
        import win32com.client  # noqa: F401
        return True
    except Exception:
        return False


def _ns():
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()  # sunucu is parcaciklari icin
    return win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")


def inbox_brief(n=15):
    ns = _ns()
    inbox = ns.GetDefaultFolder(6)  # olGetDefaultFolder: Gelen Kutusu
    items = inbox.Items
    items.Sort("[ReceivedTime]", True)
    msgs, i = [], 0
    it = items.GetFirst()
    while it is not None and len(msgs) < n and i < n * 4:
        i += 1
        try:
            if it.Class == 43:  # olMail
                rt = it.ReceivedTime
                msgs.append({"id": it.EntryID, "thread": None, "subject": it.Subject or "(konu yok)",
                             "sender": it.SenderName or "", "date": rt.strftime("%Y-%m-%dT%H:%M:%S"),
                             "read": not it.UnRead, "snippet": " ".join((it.Body or "")[:300].split())[:200], "count": 1})
        except Exception:
            pass
        it = items.GetNext()
    accounts = []
    try:
        for a in ns.Accounts:
            accounts.append({"name": a.DisplayName, "emails": [a.SmtpAddress]})
    except Exception:
        pass
    return {"state": "ok", "source": "outlook", "unread": int(inbox.UnReadItemCount), "messages": msgs,
            "accounts": accounts, "t": time.time()}


def open_message(entry_id):
    _ns().GetItemFromID(entry_id).Display()
    return {"ok": True}
