"""Daypad — macOS paketindeki gomulu sunucu.

Daypad.app (Swift kabugu) bu programi Contents/Resources/server/ icinden baslatir. Python ve tum kod paketin
icindedir; kullanicinin bilgisayarinda Python ya da Komut Satiri Araclari gerekmez.
  daypad-server            -> sunucuyu baslatir (zaten calisiyorsa hicbir sey yapmaz)
  daypad-server --headless -> ayni; CI duman testinde kullanilir
"""
import os
import sys
import urllib.error
import urllib.request

HERE = getattr(sys, "_MEIPASS", None) or os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, HERE)


def _alive(port):
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1)
    except urllib.error.HTTPError:
        return True  # 401 = sunucu calisiyor (anahtar istedi)
    except Exception:
        return False
    return True


def main():
    import server as S
    if _alive(S.PORT):
        print("Daypad zaten calisiyor", flush=True)
        return
    S.main()


if __name__ == "__main__":
    main()
