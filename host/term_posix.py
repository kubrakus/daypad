"""macOS / Linux terminali: gercek bir pty uzerinde kullanicinin kabugu (zsh/bash)."""
import fcntl
import os
import pty
import select
import signal
import struct
import subprocess
import sys
import termios


class Pty:
    def __init__(self, cwd, env, cols=80, rows=24):
        pid, fd = pty.fork()
        if pid == 0:  # cocuk surec
            try:
                os.chdir(cwd)
            except OSError:
                os.chdir(os.path.expanduser("~"))
            shell = os.environ.get("SHELL") or ("/bin/zsh" if sys.platform == "darwin" else "/bin/bash")
            os.execvpe(shell, ["-" + os.path.basename(shell)], env)
        self.pid, self.fd = pid, fd
        self.resize(cols, rows)

    def read(self, timeout=1.0):
        """bytes: veri, None: zaman asimi, b'': surec bitti."""
        r, _, _ = select.select([self.fd], [], [], timeout)
        if not r:
            return None
        try:
            return os.read(self.fd, 65536)
        except OSError:
            return b""

    def write(self, data):
        os.write(self.fd, data)

    def resize(self, cols, rows):
        try:
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        except OSError:
            pass

    def kill(self):
        try:
            os.kill(self.pid, signal.SIGHUP)
        except OSError:
            pass

    def reap(self):
        try:
            os.waitpid(self.pid, os.WNOHANG)
        except OSError:
            pass

    def cwd(self):
        """Kabugun su anki klasoru (Burada terminal / dosya gezgini esitlemesi icin)."""
        try:
            if sys.platform.startswith("linux"):
                return os.readlink(f"/proc/{self.pid}/cwd")
            out = subprocess.run(["lsof", "-a", "-p", str(self.pid), "-d", "cwd", "-Fn"],
                                 capture_output=True, text=True, timeout=3).stdout
            return next((ln[1:] for ln in out.splitlines() if ln.startswith("n")), "")
        except Exception:
            return ""


def spawn_terminal(cwd, env, cols=80, rows=24):
    return Pty(cwd, env, cols, rows)
