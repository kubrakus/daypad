"""Daypad — Windows masaustu uygulamasi.

Yerel sunucuyu (127.0.0.1) ayni surecte baslatir ve arayuzu Windows'un kendi tarayici motoruyla (WebView2)
bir uygulama penceresinde acar. Daypad zaten aciksa ikinci bir sunucu baslatmaz, yalnizca pencereyi acar.
"""
import os
import sys
import threading
import time
import urllib.request

HERE = getattr(sys, "_MEIPASS", None) or os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, HERE)


def _log_streams(data_dir):
    """Konsolsuz (pencereli) uygulamada print/hata ciktisi kaybolmasin: server.log'a yaz."""
    if sys.stdout is None or sys.stderr is None:
        os.makedirs(data_dir, exist_ok=True)
        f = open(os.path.join(data_dir, "server.log"), "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or f
        sys.stderr = sys.stderr or f


def _alive(port):
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1)
    except urllib.error.HTTPError:
        return True  # 401 = sunucu calisiyor (anahtar istedi)
    except Exception:
        return False
    return True


def main():
    import duzen as D
    _log_streams(str(D.DATA_DIR))
    import server as S
    if not _alive(S.PORT):
        threading.Thread(target=S.main, daemon=True).start()
        for _ in range(100):
            if _alive(S.PORT):
                break
            time.sleep(0.1)
    url = f"http://127.0.0.1:{S.PORT}/?token={S.TOKEN}"
    if "--headless" in sys.argv:  # test: pencere acmadan sunucuyu calistir
        print(url.replace(S.TOKEN, "***"), flush=True)
        while True:
            time.sleep(3600)
    import webview  # pywebview (WebView2)
    import winicon
    data_dir = str(D.DATA_DIR)
    win = webview.create_window("Daypad", url, width=1440, height=900, min_size=(960, 640), text_select=True,  # varsayilan False: metin secilemiyor, kopyalanamiyordu
                                js_api=AppApi(data_dir))
    win.events.shown += lambda: _quiet(winicon.apply_saved, data_dir)  # daha once secilen avatar ikonu
    webview.start()


def _quiet(fn, *a):
    try:
        return fn(*a)
    except Exception as e:  # ikon gibi kozmetik islerde hata uygulamayi durdurmasin
        print(f"ikon: {e}", flush=True)
        return {"ok": False, "error": str(e)[:200]}


class AppApi:
    """Arayuzun cagirabildigi pencere islevleri (window.pywebview.api.*)."""

    def __init__(self, data_dir):
        self._data_dir = data_dir

    def set_icon(self, pngs):
        """Avatar ikonu: pencere + Daypad'in kendi kisayollari (macOS'taki Dock ikonunun karsiligi)."""
        import winicon
        return _quiet(winicon.set_app_icon, self._data_dir, pngs)


if __name__ == "__main__":
    main()
