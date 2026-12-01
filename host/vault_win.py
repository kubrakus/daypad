"""Daypad'in kendi sifreli kasasi (Windows; disk imaji olmayan her platformda kullanilabilir).

Yapi (store klasoru, ör. ~/Daypad/Kasa.dpvault):
    vault.json      scrypt parametreleri + parolayla sarilmis veri anahtari (parola degisince yalnizca bu degisir)
    index.enc       sifreli dizin: dosya yollari -> nesne kimligi, boyut, tarih (dosya ADLARI da gizli)
    objects/<id>    her dosya ayri: 12 bayt nonce + AES-256-GCM sifreli icerik (kimlik ek veri olarak bagli)

Acikken dosyalar kullaniciya ozel bir calisma klasorune (workdir) cozulur; Daypad ve Explorer oradan kullanir.
Kilitlenirken degisen/yeni dosyalar yeniden sifrelenir, sifreli kopya cozulup DOGRULANDIKTAN sonra duz kopya silinir.
Hicbir sifreli nesne silinmez: degisen ya da kaldirilan dosyalarin eski surumleri dizindeki "trash" listesinde kalir.
Sunucu yeniden baslarsa acik kasanin anahtari Windows DPAPI ile (yalnizca bu kullanici) korunan bir oturum dosyasindan geri alinir.
"""
import base64
import hashlib
import json
import os
import secrets
import sys
import time
from pathlib import Path

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:  # paket yoksa kasa ozelligi kapali gorunur
    AESGCM = None

AVAILABLE = AESGCM is not None and hasattr(hashlib, "scrypt")
KDF = {"n": 2 ** 15, "r": 8, "p": 1}


# ---------------------------------------------------------------- oturum anahtari koruma (Windows DPAPI)

def _dpapi(data, protect):
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    src = BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    out = BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("DPAPI")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def dpapi_protect(b):
    return _dpapi(b, True)


def dpapi_unprotect(b):
    return _dpapi(b, False)


class Vault:
    kind = "daypad"

    def __init__(self, store, volname=None, workdir=None, protect=None, unprotect=None):
        self.store = Path(store)
        self.workdir = Path(workdir) if workdir else Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Daypad" / "KasaAcik"
        win = sys.platform == "win32"
        self._protect = protect or (dpapi_protect if win else None)
        self._unprotect = unprotect or (dpapi_unprotect if win else None)
        self._dek = None

    # -------------------------------------------------------------- yardimcilar
    @property
    def _meta(self):
        return self.store / "vault.json"

    @property
    def _session(self):
        return self.workdir.parent / ".kasa-oturum"

    @staticmethod
    def _kek(pw, salt, kdf):
        return hashlib.scrypt(pw.encode("utf-8"), salt=salt, n=kdf["n"], r=kdf["r"], p=kdf["p"], maxmem=128 * 1024 * 1024, dklen=32)

    @staticmethod
    def _seal(key, data, aad):
        n = secrets.token_bytes(12)
        return n + AESGCM(key).encrypt(n, data, aad)

    @staticmethod
    def _open(key, blob, aad):
        return AESGCM(key).decrypt(blob[:12], blob[12:], aad)

    def _write_atomic(self, path, data):
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)

    def _load_index(self, dek):
        p = self.store / "index.enc"
        return json.loads(self._open(dek, p.read_bytes(), b"index")) if p.exists() else {"v": 1, "files": {}, "trash": []}

    def _save_index(self, dek, idx):
        self._write_atomic(self.store / "index.enc", self._seal(dek, json.dumps(idx).encode(), b"index"))

    def _unwrap(self, pw):
        m = json.loads(self._meta.read_text())
        try:
            return self._open(self._kek(pw, base64.b64decode(m["salt"]), m["kdf"]), base64.b64decode(m["wrapped"]), b"dek")
        except Exception:
            raise PermissionError("sifre yanlis")

    def _session_dek(self):
        if self._dek:
            return self._dek
        if self._unprotect and self._session.exists():
            try:
                self._dek = self._unprotect(self._session.read_bytes())
            except Exception:
                return None
        return self._dek

    # -------------------------------------------------------------- arayuz
    def exists(self):
        return self._meta.exists()

    def mounted(self):
        return str(self.workdir) if self.workdir.exists() and self.exists() else None

    def create(self, pw):
        if not AVAILABLE:
            raise RuntimeError("Kasa için şifreleme kütüphanesi bulunamadı")
        if self.exists():
            raise ValueError("kasa zaten var")
        (self.store / "objects").mkdir(parents=True, exist_ok=True)
        salt, dek = secrets.token_bytes(16), secrets.token_bytes(32)
        meta = {"v": 1, "cipher": "AES-256-GCM", "kdf_name": "scrypt", "kdf": KDF, "salt": base64.b64encode(salt).decode(),
                "wrapped": base64.b64encode(self._seal(self._kek(pw, salt, KDF), dek, b"dek")).decode()}
        self._write_atomic(self._meta, json.dumps(meta, indent=1).encode())
        self._save_index(dek, {"v": 1, "files": {}, "trash": []})

    def unlock(self, pw):
        dek = self._unwrap(pw)  # yanlissa PermissionError
        self._dek = dek
        idx = self._load_index(dek)
        self.workdir.mkdir(parents=True, exist_ok=True)
        for rel, ent in idx["files"].items():
            dst = self.workdir / rel
            if dst.exists():  # onceki oturumdan kalan (kilitlenmemis) kopya: ustune yazma, kullanicinin degisikligi olabilir
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            data = self._open(dek, (self.store / "objects" / ent["id"]).read_bytes(), ent["id"].encode())
            dst.write_bytes(data)
            os.utime(dst, (ent["mtime"], ent["mtime"]))
        # su an acik klasorde bulunan dosyalar (kilitlerken "kullanici kaldirdi" ayrimi icin; dizinle birlikte sifreli)
        idx["materialized"] = sorted(p.relative_to(self.workdir).as_posix() for p in self.workdir.rglob("*") if p.is_file())
        self._save_index(dek, idx)
        if self._protect:
            self._session.write_bytes(self._protect(dek))

    def lock(self, force=False):
        if not self.workdir.exists():
            return
        dek = self._session_dek()
        if not dek:
            raise RuntimeError("Kasa anahtarı bulunamadı; Kasa'yı şifrenle bir kez açıp tekrar kilitle")
        idx = self._load_index(dek)
        seen, busy, now = set(), [], time.time()
        for dp, _, fns in os.walk(self.workdir):
            for fn in fns:
                fp = Path(dp) / fn
                rel = fp.relative_to(self.workdir).as_posix()
                seen.add(rel)
                st = fp.stat()
                ent = idx["files"].get(rel)
                if ent and ent["size"] == st.st_size and abs(ent["mtime"] - st.st_mtime) < 1:
                    continue  # degismemis
                try:
                    data = fp.read_bytes()
                except OSError:
                    busy.append(rel)
                    continue
                oid = secrets.token_hex(16)
                obj = self.store / "objects" / oid
                self._write_atomic(obj, self._seal(dek, data, oid.encode()))
                if self._open(dek, obj.read_bytes(), oid.encode()) != data:  # dogrulama
                    raise RuntimeError("Şifreli kopya doğrulanamadı; hiçbir şey silinmedi")
                if ent:
                    idx["trash"].append({"path": rel, "id": ent["id"], "replaced": now})
                idx["files"][rel] = {"id": oid, "size": st.st_size, "mtime": st.st_mtime}
        opened = set(idx.get("materialized", idx["files"].keys()))
        for rel in [r for r in idx["files"] if r in opened and r not in seen]:  # acikken kullanicinin kaldirdiklari
            idx["trash"].append({"path": rel, "id": idx["files"].pop(rel)["id"], "removed": now})
        if busy and not force:
            self._save_index(dek, idx)
            raise RuntimeError("Kasada açık bir dosya var; kapatıp tekrar dene (ya da zorla kilitle)")
        self._save_index(dek, idx)
        # Duz kopyalari kaldir: YALNIZCA sifreli kopyasi dogrulanmis dosyalar. Okunamayan (acik) dosyalara asla dokunulmaz.
        keep = set(busy)
        for rel in seen - keep:
            try:
                (self.workdir / rel).unlink()
            except OSError:
                keep.add(rel)
        idx["materialized"] = sorted(keep)
        self._save_index(dek, idx)
        for dp, dns, fns in sorted(os.walk(self.workdir), key=lambda x: -len(x[0])):
            if not os.listdir(dp):
                try:
                    os.rmdir(dp)
                except OSError:
                    pass
        if keep:
            return  # bazi dosyalar acik kaldi: kasa acik gorunmeye devam eder, anahtar korunur
        if self._session.exists():
            self._session.unlink()
        self._dek = None

    def chpass(self, old, new):
        dek = self._unwrap(old)
        m = json.loads(self._meta.read_text())
        salt = secrets.token_bytes(16)
        m.update(salt=base64.b64encode(salt).decode(), kdf=KDF,
                 wrapped=base64.b64encode(self._seal(self._kek(new, salt, KDF), dek, b"dek")).decode())
        self._write_atomic(self._meta, json.dumps(m, indent=1).encode())
