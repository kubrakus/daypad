"""macOS kasasi: AES-256 sifreli APFS disk imaji (hdiutil). Davranis onceki surumle ayni."""
import os
import plistlib
import subprocess
from pathlib import Path


def _hdiutil(args, password_bytes=None, timeout=120):
    r = subprocess.run(["hdiutil", *args], input=password_bytes, capture_output=True, timeout=timeout)
    return r.returncode, (r.stderr or r.stdout).decode("utf-8", "replace").strip()


class Vault:
    kind = "disk-image"

    def __init__(self, store, volname, workdir=None):
        self.store, self.volname = Path(store), volname

    def exists(self):
        return self.store.exists()

    def mounted(self):
        """Acik ise baglama noktasi, degilse None."""
        if not self.store.exists():
            return None
        try:
            info = plistlib.loads(subprocess.run(["hdiutil", "info", "-plist"], capture_output=True, timeout=10).stdout)
        except Exception:
            return None
        target = os.path.realpath(self.store)
        for img in info.get("images", []):
            if os.path.realpath(img.get("image-path", "")) == target:
                for ent in img.get("system-entities", []):
                    if ent.get("mount-point"):
                        return ent["mount-point"]
        return None

    def create(self, pw):
        self.store.parent.mkdir(parents=True, exist_ok=True)
        rc, out = _hdiutil(["create", "-size", "50g", "-type", "SPARSEBUNDLE", "-fs", "APFS", "-encryption", "AES-256",
                            "-stdinpass", "-volname", self.volname, str(self.store)], pw.encode() + b"\0", timeout=300)
        if rc != 0:
            raise RuntimeError(out)

    def unlock(self, pw):
        rc, out = _hdiutil(["attach", "-stdinpass", "-nobrowse", "-noautoopen", str(self.store)], pw.encode() + b"\0")
        if rc != 0:
            raise PermissionError("sifre yanlis" if "Authentication" in out or "kimlik" in out.lower() else out[:200])

    def lock(self, force=False):
        m = self.mounted()
        if not m:
            return
        rc, out = _hdiutil(["detach", m] + (["-force"] if force else []))
        if rc != 0:
            raise RuntimeError("Kasada acik bir dosya var; kapatip tekrar dene (ya da zorla kilitle). " + out[:160])

    def chpass(self, old, new):
        rc, out = _hdiutil(["chpass", "-oldstdinpass", "-newstdinpass", str(self.store)],
                           old.encode() + b"\0" + new.encode() + b"\0")
        if rc != 0:
            raise PermissionError("eski sifre yanlis" if "Authentication" in out else out[:200])
