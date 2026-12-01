"""Windows: OneNote masaustu uygulamasi (OneNote 2016 / Microsoft 365) — COM arayuzu, hesap izni gerekmez.

"OneNote for Windows 10" (Magaza surumu) bu arayuzu desteklemez. Daypad sayfalari okur, yeni sayfa ekler, sayfayi
OneNote'ta acar. Silme OneNote'un kendi geri donusum kutusuna gider (OneNote orada 60 gun tutar).
"""
import html
import re
import sys
import xml.etree.ElementTree as ET

NS = "http://schemas.microsoft.com/office/onenote/2013/onenote"
_N = {"one": NS}


def available():
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"OneNote.Application\CLSID"):
            return True
    except OSError:
        return False


def _app():
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:  # tur kutuphanesiyle: 'out' parametreleri donus degeri olarak gelir
        return win32com.client.gencache.EnsureDispatch("OneNote.Application")
    except Exception:
        return win32com.client.Dispatch("OneNote.Application")


def _xml(s):
    return ET.fromstring(s)


def _plain(t):
    return html.unescape(re.sub(r"<[^>]+>", "", t or ""))


def hierarchy():
    """Defterler > bolumler > sayfalar."""
    root = _xml(_app().GetHierarchy("", 4))  # 4 = hsPages
    out = []
    for sec in root.iter(f"{{{NS}}}Section"):
        if sec.get("isInRecycleBin") == "true" or sec.get("isDeletedPages") == "true":
            continue
        for pg in sec.findall("one:Page", _N):
            if pg.get("isInRecycleBin") == "true":
                continue
            out.append({"id": pg.get("ID"), "name": pg.get("name") or "Adsız sayfa", "md": pg.get("lastModifiedTime", ""),
                        "section": sec.get("name", ""), "section_id": sec.get("ID")})
    return out


def sections():
    root = _xml(_app().GetHierarchy("", 2))  # 2 = hsSections
    out = []
    for nb in root.findall("one:Notebook", _N):
        for sec in nb.iter(f"{{{NS}}}Section"):
            if sec.get("isInRecycleBin") != "true" and sec.get("isDeletedPages") != "true":
                out.append({"id": sec.get("ID"), "name": f"{nb.get('name', '')} › {sec.get('name', '')}"})
    return out


def page_text(pid):
    root = _xml(_app().GetPageContent(pid, 0))
    title = " ".join(_plain(t.text) for t in root.findall("one:Title//one:T", _N)).strip()
    lines = []
    for oe in root.iter(f"{{{NS}}}OE"):
        if any(p is oe for p in root.findall("one:Title//one:OE", _N)):
            continue
        txt = " ".join(_plain(t.text) for t in oe.findall("one:T", _N)).strip()
        if txt:
            lines.append(txt)
    return title or "Adsız sayfa", "\n".join(lines)


def create(section_id, title, md):
    app = _app()
    if not section_id:
        secs = sections()
        if not secs:
            raise RuntimeError("OneNote'ta bölüm bulunamadı")
        section_id = secs[0]["id"]
    pid = app.CreateNewPage(section_id, 0)
    cdata = lambda s: "<![CDATA[" + html.escape(s).replace("]]>", "]]&gt;") + "]]>"
    body = "".join(f"<one:OE><one:T>{cdata(ln)}</one:T></one:OE>" for ln in md.splitlines() if ln.strip())
    app.UpdatePageContent(f'<one:Page xmlns:one="{NS}" ID="{pid}"><one:Title><one:OE><one:T>{cdata(title)}</one:T></one:OE></one:Title>'
                          f"<one:Outline><one:OEChildren>{body}</one:OEChildren></one:Outline></one:Page>")
    return pid


def delete(pid):
    _app().DeleteHierarchy(pid)  # OneNote geri donusum kutusuna gider


def show(pid):
    _app().NavigateTo(pid)
