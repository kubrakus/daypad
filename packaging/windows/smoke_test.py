"""Windows duman testi (GitHub Actions'ta, gercek Windows makinesinde calisir).

Gecici bir veri klasoruyla sunucuyu baslatir ve temel ozellikleri dener. Hata olursa cikis kodu 1.
"""
import json
import os
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="daypad-test-")
os.environ["DAYPAD_DATA_DIR"] = os.path.join(TMP, "data")
os.environ["DUZEN_PORT"] = "47899"

FAILS = []


def check(cond, msg):
    # sys.__stdout__: sunucunun arka plan indekslemesi sys.stdout'u gecici olarak yonlendirir; sonuclar kaybolmasin
    print(("OK   " if cond else "FAIL ") + msg, flush=True, file=sys.__stdout__)
    if not cond:
        FAILS.append(msg)


import duzen as D  # noqa: E402

D.ROOT_DIR = __import__("pathlib").Path(TMP) / "Daypad"
D.VAULT_IMG = D.ROOT_DIR / "Kasa.dpvault"
import host as H  # noqa: E402
import server as S  # noqa: E402

check(H.NAME == "win", f"platform: {H.NAME}")
check(H.CAPS["terminal"] and H.CAPS["vault"], f"yetenekler: {H.CAPS}")

threading.Thread(target=S.main, daemon=True).start()
for _ in range(100):
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{S.PORT}/api/ping", timeout=1)
        break
    except urllib.error.HTTPError:
        break
    except Exception:
        time.sleep(0.1)


def api(path, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{S.PORT}{path}", headers={"X-Duzen-Token": S.TOKEN, "Content-Type": "application/json"},
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw) if raw[:1] in (b"{", b"[") else raw


html = urllib.request.urlopen(f"http://127.0.0.1:{S.PORT}/?token={S.TOKEN}", timeout=10).read()
check(b"<html" in html and S.TOKEN.encode() in html, "arayuz sayfasi sunuluyor")
check(api("/api/caps")["platform"] == "win", "/api/caps")
st = api("/api/settings")
check(st["addons"]["mail"] is False and st["addons"]["calendar"] is False, "Windows'ta Posta/Takvim varsayilan kapali")
check(isinstance(api("/api/apps"), list), "kurulu uygulamalar listesi")

# notlar (Daypad notlari)
api("/api/note", {"text": "Windows notu\nmerhaba"})
notes = api("/api/notes?force=1")
items = notes if isinstance(notes, list) else notes.get("items", [])
check(any(n["name"] == "Windows notu" for n in items), "not ekleme / listeleme")

# kasa
r = api("/api/vault/create", {"password": "test-sifre-123"})
check(r.get("unlocked"), "kasa olusturuldu ve acildi")
open(os.path.join(r["mount"], "gizli.txt"), "w").write("icerik")
r = api("/api/vault/lock", {})
check(not r.get("unlocked"), "kasa kilitlendi")
r = api("/api/vault/unlock", {"password": "test-sifre-123"})
check(r.get("unlocked") and open(os.path.join(r["mount"], "gizli.txt")).read() == "icerik", "kasa yeniden acildi, icerik yerinde")
api("/api/vault/lock", {})

# terminal (ConPTY + PowerShell)
p = H.spawn_terminal(TMP, dict(os.environ), 100, 30)
p.write(b"Write-Output ('DAYPAD_' + (40+2))\r\n")
out, t = b"", time.time()
while time.time() - t < 20 and b"DAYPAD_42" not in out:
    d = p.read(0.5)
    if d:
        out += d
check(b"DAYPAD_42" in out, "terminal: PowerShell komutu calisti")
p.kill()

# anahtar saklama (Kimlik Bilgisi Yoneticisi)
H.secret_set("Daypad TEST", "acct", '{"k":"değer \\"tırnak\\""}')
check(H.secret_get("Daypad TEST", "acct") == '{"k":"değer \\"tırnak\\""}', "Kimlik Bilgisi Yoneticisi: yaz/oku")
H.secret_delete("Daypad TEST", "acct")
check(not H.secret_exists("Daypad TEST", "acct"), "Kimlik Bilgisi Yoneticisi: sil")

# Windows karsiliklari: Outlook / takvim aboneligi / Slack / muzik (CI makinesinde bu uygulamalar yok: hatasiz geri cekilmeli)
import datetime as _dt  # noqa: E402

import icscal as ICS  # noqa: E402
import media as MED  # noqa: E402
import slacknotif as SN  # noqa: E402
import winmail as WM  # noqa: E402
check(H.CAPS["calendar"] and H.CAPS["slack"], "takvim aboneligi ve Slack destekleniyor")
check(H.CAPS["music"], "ortak medya kontrolleri (winrt) yuklu")
check(isinstance(WM.available(), bool), f"Outlook kontrolu hatasiz (kurulu: {WM.available()})")
off = api("/api/mail")
check(off.get("state") == "disabled", "kapali Posta eklentisine istek islenmiyor")
api("/api/settings", {"addons": {"mail": True, "calendar": True}})  # kullanici eklentileri acti
m = api("/api/mail")
check(m.get("state") in ("ok", "mail_setup"), f"/api/mail: {m.get('state')} {m.get('reason', '')}")
check(isinstance(MED.now(), dict), f"muzik: su an calan sorgusu hatasiz ({MED.now().get('running')})")
check(isinstance(SN.status(), dict), f"Slack bildirim veritabani kontrolu hatasiz ({SN.status().get('ok')})")
now = _dt.datetime.now().astimezone()
ics = ("BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:a\nSUMMARY:Toplanti\nDTSTART;TZID=Europe/Istanbul:" + (now + _dt.timedelta(days=1)).strftime("%Y%m%d")
       + "T150000\nDURATION:PT1H\nEND:VEVENT\nEND:VCALENDAR")
evs = ICS.events_from(ics, "", now, now + _dt.timedelta(days=3))
check(len(evs) == 1 and evs[0]["start"].endswith("T12:00:00Z"), "takvim aboneligi: saat dilimi (tzdata) dogru")
c = api("/api/calendar")
check(c.get("setup") is True, "takvim: abonelik yokken kurulum istemi")
ICS.add("https://example.com/test.ics")
check([x["host"] for x in api("/api/calendar/ics")["items"]] == ["example.com"], "takvim adresi gizli saklandi, arayuze yalnizca alan adi gidiyor")
ICS.remove(0)

# Masaustu/Indirilenler: Windows'un bildirdigi gercek yer (OneDrive'a yonlendirilmis olabilir)
ud = H.user_dirs()
check(all(k in ud for k in ("Desktop", "Downloads", "Documents")) and D.expand("~/Desktop") == ud["Desktop"],
      f"kullanici klasorleri Windows'tan aliniyor ({ud['Desktop']})")
check(D.tilde(str(ud["Desktop"]) + "\\x.txt") == "~/Desktop/x.txt", "gercek Masaustu yolu ~/Desktop olarak gosteriliyor")
fake = __import__("pathlib").Path(TMP) / "OneDrive" / "Masaüstü"
fake.mkdir(parents=True, exist_ok=True)
(fake / "rapor.pdf").write_text("x")
D._UDIRS = dict(ud, Desktop=fake)  # OneDrive'a yonlendirilmis Masaustu benzetimi
try:
    check(D.expand("~/Desktop/rapor.pdf") == fake / "rapor.pdf", "yonlendirilmis Masaustu: ~/Desktop dogru klasore gidiyor")
    check(S.safe_path("~/Desktop/rapor.pdf").lower().endswith("rapor.pdf"), "yonlendirilmis Masaustu: dosya acma izni var")
    _rules = D.load_rules
    D.load_rules = lambda: dict(_rules(), sources=["~/Desktop", "~/YokBoyleBirKlasor"])
    plan = D.build_plan()
    D.load_rules = _rules
    check(any(i["name"] == "rapor.pdf" and i["source"] == "Desktop" for i in plan["items"]),
          "plan: yonlendirilmis Masaustu okunuyor, olmayan klasor atlaniyor")
except Exception as e:
    check(False, f"yonlendirilmis Masaustu: {type(e).__name__}: {e}")
finally:
    D._UDIRS = None
try:
    ov = api("/api/overview")
    check(isinstance(ov, dict) and "error" not in ov, "ana sayfa (genel bakis) yukleniyor")
except urllib.error.HTTPError as e:
    check(False, f"ana sayfa yuklenemedi: {e.read()[:300]!r}")
check(S._under("C:\\Users\\a\\Belge.txt", "c:\\users\\A") and not S._under("C:\\Users\\ab", "C:\\Users\\a"),
      "yol kontrolu Windows ayiricisi ve buyuk/kucuk harfle dogru")

# Arayuze giden yollar '/' bicimli: JS metninde \\b, \\U gibi kacislar olusmasin, klasorler arasinda gezilebilsin
fwd = S.HOME.replace("\\", "/")
check(('const HOME = "' + fwd + '"').encode() in urllib.request.urlopen(f"http://127.0.0.1:{S.PORT}/?token={S.TOKEN}", timeout=10).read(),
      "arayuze ev klasoru '/' bicimiyle yerlestiriliyor")
ls = api("/api/ls?" + urllib.parse.urlencode({"path": fwd}))
check(ls.get("path", "").replace("\\", "/") == ls.get("path") and all("\\" not in e["path"] for e in ls.get("entries", [])),
      "dosya listesi '/' bicimli yollar donduruyor")
sub = next((e["path"] for e in ls.get("entries", []) if e.get("is_dir") and e["name"] in ("Desktop", "Documents", "Downloads")), None)
if sub:
    try:
        check(api("/api/ls?" + urllib.parse.urlencode({"path": sub})).get("path") == sub, f"alt klasore gezinme calisiyor ({sub})")
    except urllib.error.HTTPError as e:
        check(False, f"alt klasore gezinme: {e.code} {e.read()[:200]!r}")
try:
    api("/api/ls?" + urllib.parse.urlencode({"path": fwd + "/AppData"}))
    check(False, "AppData kapali olmali")
except urllib.error.HTTPError as e:
    check(e.code == 403, "AppData gezinmeye kapali")
F = api("/api/folders")
check(any(d["path"].upper().startswith("C:") for d in F["drives"]), f"diskler listeleniyor ({[d['label'] for d in F['drives']]})")
check(F["root_lock"] == "vault", "kasa varken Daypad klasoru degistirilemiyor")
try:
    api("/api/folders", {"root": TMP.replace("\\", "/") + "/Baska"})
    check(False, "kasa varken klasor degisikligi reddedilmeliydi")
except urllib.error.HTTPError as e:
    check(e.code in (400, 403, 500), "kasa varken klasor degisikligi reddedildi")
ext = __import__("pathlib").Path(TMP) / "EkDisk"
ext.mkdir(exist_ok=True)
(ext / "dosya.txt").write_text("x")
F = api("/api/folders", {"extra_roots": [str(ext).replace("\\", "/")]})
check(len(F["extra_roots"]) == 1, "ek klasor izinlere eklendi")
check(S.safe_path(str(ext / "dosya.txt")).lower().endswith("dosya.txt"), "izin verilen ek klasorde dosya acilabiliyor")
api("/api/folders", {"extra_roots": []})
try:
    S.safe_path(str(ext / "dosya.txt"))
    check(TMP.lower().startswith(S.HOME.lower()), "izin kaldirilinca ek klasor kapandi")
except PermissionError:
    check(True, "izin kaldirilinca ek klasor kapandi")
# Not araci: Markdown klasoru (Obsidian vb.) — ekle / oku / sil (.trash) / geri al
import notestore as NS  # noqa: E402
import onenote as ON  # noqa: E402
nv = __import__("pathlib").Path(TMP) / "Kasa-disi-notlar"
(nv / "Proje").mkdir(parents=True, exist_ok=True)
(nv / "Proje" / "toplanti.md").write_text("# Toplantı notu\nKubernetes yükseltme", encoding="utf-8")
cfg = api("/api/notes/config", {"provider": "folder", "folder": str(nv).replace("\\", "/")})
check(cfg["provider"] == "folder", "not araci: Markdown klasoru secildi")
ra = NS.read_all()
check("Toplantı notu" in ra["names"], "klasordeki notlar okunuyor (alt klasor dahil)")
nid = NS.add("# Yeni fikir\nmadde", markdown=True)
check((nv / "Yeni fikir.md").exists(), "yeni not klasore .md olarak yazildi")
check(NS.delete(nid).get("ok") and (nv / ".trash" / "Yeni fikir.md").exists(), "silinen not .trash klasorune tasindi")
check(NS.restore(NS.trash()[0]["id"]).get("ok") and (nv / "Yeni fikir.md").exists(), "not geri alindi")
check(isinstance(cfg.get("editors"), list) and any(e["name"] == "Notepad" for e in cfg["editors"]), f"duzenleyiciler listeleniyor ({[e['name'] for e in cfg['editors']]})")
check(isinstance(ON.available(), bool), f"OneNote kontrolu hatasiz (kurulu: {ON.available()})")
api("/api/notes/config", {"provider": "daypad"})
L = api("/api/localai")
check(isinstance(L.get("running"), list) and L.get("ram_gb", 0) > 0, f"yerel yapay zeka durumu ({L.get('ram_gb')} GB, kurulum: {L.get('installer') or 'yok'})")
check(L.get("omlx", {}).get("supported") is False, "oMLX Windows'ta gizli (yalnizca Apple Silicon Mac)")
# Takvim daveti: oku + katilim yaniti (METHOD:REPLY) uret
import invite as INV  # noqa: E402
ICS = ("BEGIN:VCALENDAR\r\nMETHOD:REQUEST\r\nBEGIN:VTIMEZONE\r\nTZID:Europe/Istanbul\r\nEND:VTIMEZONE\r\nBEGIN:VEVENT\r\n"
       "DTSTART;TZID=Europe/Istanbul:20300107T153000\r\nDTEND;TZID=Europe/Istanbul:20300107T160000\r\n"
       "ORGANIZER;CN=Ali Veli:mailto:ali@example.com\r\nUID:abc123@example.com\r\nSEQUENCE:2\r\nSUMMARY:Deneme toplantısı\r\n"
       "ATTENDEE;CUTYPE=INDIVIDUAL;PARTSTAT=NEEDS-ACTION;RSVP=\r\n TRUE;CN=Ben:mailto:ben@example.com\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
iv = INV.for_me(ICS, ["BEN@example.com"])
check(iv and iv["partstat"] == "NEEDS-ACTION" and iv["organizer"] == "ali@example.com", "davet okundu (katilim durumu, duzenleyen)")
rp, _ = INV.reply(ICS, "ben@example.com", "accept", "Ben")
check("METHOD:REPLY" in rp and "UID:abc123@example.com" in rp and "SEQUENCE:2" in rp and "PARTSTAT=ACCEPTED" in rp
      and "TZID:Europe/Istanbul" in rp and "NEEDS-ACTION" not in rp, "davet yaniti (METHOD:REPLY) dogru uretildi")
c1, c2 = D.db(), D.db()
c1.execute("BEGIN IMMEDIATE"); c1.execute("INSERT OR REPLACE INTO opens VALUES('x',1,1)")
check(c2.execute("SELECT count(*) FROM files").fetchone() is not None, "indeks yazilirken okuma kilitlenmiyor (WAL)")
c1.rollback()

# Kendi kuralin: "fatura" gecen dosyalar secilen klasore (D: gibi baska bir yer)
kdest = __import__("pathlib").Path.home() / "Documents" / ("daypad-test-faturalar-" + os.path.basename(TMP))  # TMP AppData altinda: sistem klasoru sayilir
kdest.mkdir(parents=True, exist_ok=True)
fr = api("/api/folders", {"custom_rules": [{"kw": "Fatura", "dest": str(kdest).replace("\\", "/")}]})
check(len(fr.get("custom_rules") or []) == 1 and fr.get("win") is True, "kendi kurali kaydedildi")
cm = D.custom_match(D.custom_rules(), "2026 FATURA Şubat.pdf")
check(bool(cm) and os.path.normcase(cm["dest"]) == os.path.normcase(str(kdest)), "kural eslesiyor (buyuk/kucuk harf, Turkce harf)")
try:
    api("/api/folders", {"custom_rules": [{"kw": "x1", "dest": os.environ.get("APPDATA", "C:\\Users")}]})
    check(False, "sistem klasoru hedef olarak reddedildi")
except urllib.error.HTTPError:
    check(True, "sistem klasoru hedef olarak reddedildi")
api("/api/folders", {"custom_rules": []})
# Bastan basla: ayarlar silinmez, yedege tasinir; sihirbaz yeniden acilir
rs = api("/api/reset-settings", {})
check(rs.get("ok") and not D.SETTINGS_FILE.exists() and any(D.DATA_DIR.glob("settings.yedek-*.json")), "ayarlar sifirlandi (yedege tasindi, silinmedi)")
check(api("/api/settings").get("onboarded") is not True, "sifirlamadan sonra karsilama sihirbazi acilir")

# Uygulama ikonu (avatar): .ico olusturma, Windows'un okuyabilmesi, yalnizca Daypad kisayollarinin degismesi
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import winicon as WI  # noqa: E402
import base64 as _b64  # noqa: E402
import shutil as _sh  # noqa: E402

png = open(os.path.join(ROOT, "helpers", "daypad-icon.png"), "rb").read()
urls = {s: "data:image/png;base64," + _b64.b64encode(png).decode() for s in (256, 32)}
ico_path = WI.save_icon(os.path.join(TMP, "icon"), WI.decode_pngs(urls))
raw = open(ico_path, "rb").read()
check(raw[:4] == b"\x00\x00\x01\x00" and int.from_bytes(raw[4:6], "little") == 2, "avatar ikonu .ico olarak yazildi")
u = WI._user32()
check(bool(u.LoadImageW(None, ico_path, 1, 32, 32, 0x10)), "Windows .ico dosyasini okuyabiliyor (LoadImage)")
import win32com.client  # noqa: E402

lnk_dir = os.path.join(TMP, "kisayollar")
os.makedirs(lnk_dir)
fake_exe = os.path.join(TMP, "Daypad.exe")
_sh.copy(sys.executable, fake_exe)
sh = win32com.client.Dispatch("WScript.Shell")
for name, target in (("Daypad.lnk", fake_exe), ("Baska.lnk", sys.executable)):
    sc = sh.CreateShortcut(os.path.join(lnk_dir, name)); sc.TargetPath = target; sc.Save()
n = WI.update_shortcuts(fake_exe, ico_path, dirs=[lnk_dir])
loc = sh.CreateShortcut(os.path.join(lnk_dir, "Daypad.lnk")).IconLocation
check(n == 1 and WI._icon_is(loc, ico_path), f"Daypad kisayolunun ikonu degisti ({n} kisayol, ikon: {loc})")
check(not WI._icon_is(sh.CreateShortcut(os.path.join(lnk_dir, "Baska.lnk")).IconLocation, ico_path), "baska uygulamanin kisayoluna dokunulmadi")
check(WI.update_shortcuts(fake_exe, ico_path, dirs=[lnk_dir]) == 0, "ayni ikon tekrar yazilmiyor")

print(f"\n{len(FAILS)} hata" if FAILS else "\nTum testler gecti", flush=True)
sys.exit(1 if FAILS else 0)
