"""Windows terminali: PowerShell, Windows'un sanal terminali ConPTY uzerinde (pywinpty).

pywinpty Windows paketiyle birlikte gelir (PyInstaller). Yoksa terminal ozelligi kapali gorunur.
"""
import os
import queue
import shutil
import threading

try:
    from winpty import PtyProcess  # pywinpty
except ImportError:  # paket yoksa terminal yok
    PtyProcess = None

AVAILABLE = PtyProcess is not None


def _shell():
    # PowerShell 7 varsa onu, yoksa Windows ile gelen PowerShell 5'i kullan
    return shutil.which("pwsh") or shutil.which("powershell") or os.environ.get("COMSPEC", "cmd.exe")


class Pty:
    def __init__(self, cwd, env, cols=80, rows=24):
        if not AVAILABLE:
            raise RuntimeError("Terminal için pywinpty gerekli")
        if not os.path.isdir(cwd):
            cwd = os.path.expanduser("~")
        self.p = PtyProcess.spawn([_shell(), "-NoLogo"] if "powershell" in _shell().lower() or "pwsh" in _shell().lower()
                                  else [_shell()], cwd=cwd, env=env, dimensions=(rows, cols))
        self.pid = self.p.pid
        self.q = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        # winpty okumasi bloklar; ayri bir is parcaciginda okuyup kuyruga at
        while True:
            try:
                s = self.p.read(65536)
            except EOFError:
                self.q.put(b"")
                return
            except Exception:
                self.q.put(b"")
                return
            if s:
                self.q.put(s.encode("utf-8", "replace") if isinstance(s, str) else s)

    def read(self, timeout=1.0):
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None if self.p.isalive() else b""

    def write(self, data):
        self.p.write(data.decode("utf-8", "replace") if isinstance(data, bytes) else data)

    def resize(self, cols, rows):
        try:
            self.p.setwinsize(rows, cols)
        except Exception:
            pass

    def kill(self):
        try:
            self.p.terminate(force=True)
        except Exception:
            pass

    def reap(self):
        pass

    def cwd(self):
        return ""  # Windows'ta baska bir surecin klasoru guvenilir okunamiyor


def spawn_terminal(cwd, env, cols=80, rows=24):
    return Pty(cwd, env, cols, rows)
