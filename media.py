"""Müzik çalar kontrolü — Spotify (yoksa Apple Müzik). Uygulama kapalıysa ASLA kendiliğinden açmaz (sadece arama/çal isteğinde).
İlk kullanımda macOS 'Daypad, Spotify'ı kontrol etmek istiyor' diye bir kez izin sorar."""
import os
import subprocess
import sys
import urllib.parse

WIN = sys.platform == "win32"


# ---------------------------------------------------------------- Windows: ortak medya kontrolleri (SMTC)
# Spotify, tarayicida YouTube, Medya Oynatici ... Windows'un "su an calan" paneline ne yaziyorsa onu kontrol eder.

def _win_session():
    import asyncio

    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as M

    async def go():
        return (await M.request_async()).get_current_session()
    return asyncio.run(go()), asyncio


def _win_now():
    try:
        s, asyncio = _win_session()
    except Exception as e:
        return {"running": False, "error": str(e)[:120]}
    if s is None:
        return {"running": False}

    async def props():
        return await s.try_get_media_properties_async()
    p = asyncio.run(props())
    info, tl = s.get_playback_info(), s.get_timeline_properties()
    state = {4: "playing", 5: "paused"}.get(int(info.playback_status), "stopped")
    app = (s.source_app_user_model_id or "").split("!")[0]
    player = "Spotify" if "spotify" in app.lower() else ("Tarayıcı" if any(b in app.lower() for b in ("chrome", "msedge", "firefox")) else app)
    secs = lambda t: t.total_seconds() if hasattr(t, "total_seconds") else 0
    return {"running": True, "player": player, "name": p.title or "", "artist": p.artist or "", "album": p.album_title or "",
            "state": state, "duration": secs(tl.end_time), "position": secs(tl.position), "artwork": ""}


def _win_cmd(c, q=""):
    if c == "search":
        q = (q or "").strip()
        if not q:
            raise ValueError("ne aranacak?")
        os.startfile("spotify:search:" + urllib.parse.quote(q))  # Spotify yoksa Windows uygun uygulamayi sorar
        return {"ok": True, "player": "Spotify", "searched": q, "played": False}
    s, asyncio = _win_session()
    if s is None:
        raise RuntimeError("Şu an çalan bir şey yok")
    fn = {"playpause": s.try_toggle_play_pause_async, "play": s.try_play_async, "pause": s.try_pause_async,
          "next": s.try_skip_next_async, "previous": s.try_skip_previous_async}.get(c)
    if not fn:
        raise ValueError("bilinmeyen komut")

    async def go():
        return await fn()
    asyncio.run(go())
    return {"ok": True, "player": "Windows"}

APPS = (("Spotify", "/Applications/Spotify.app"), ("Music", "/System/Applications/Music.app"))


def _running(name):
    return subprocess.run(["pgrep", "-x", name], capture_output=True).returncode == 0


def _osa(script, timeout=6):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:200])
    return r.stdout.strip()


def player():
    for name, path in APPS:
        if _running(name):
            return name
    return None


def now():
    if WIN:
        return _win_now()
    p = player()
    if not p:
        import os
        return {"running": False, "installed": [n for n, path in APPS if os.path.exists(path)]}
    art = ' & "|" & (artwork url of current track)' if p == "Spotify" else ' & "|"'
    try:
        out = _osa(f'tell application "{p}" to return (name of current track) & "|" & (artist of current track) & "|" & '
                   f'(album of current track) & "|" & (player state as string) & "|" & (duration of current track) & "|" & '
                   f'(player position){art}')
    except subprocess.TimeoutExpired:
        return {"running": True, "player": p, "needs_permission": True}
    except RuntimeError as e:
        msg = str(e)
        return {"running": True, "player": p, "needs_permission": "-1743" in msg or "authoriz" in msg.lower(), "error": msg}
    parts = (out.split("|") + [""] * 7)[:7]
    name, artist, album, state, dur, pos, art_url = parts
    try:
        dur = float(dur) / (1000 if p == "Spotify" else 1)
    except ValueError:
        dur = 0
    try:
        pos = float(pos)
    except ValueError:
        pos = 0
    return {"running": True, "player": p, "name": name, "artist": artist, "album": album, "state": state,
            "duration": dur, "position": pos, "artwork": art_url if art_url.startswith("https://") else ""}


def cmd(c, q=""):
    if WIN:
        return _win_cmd(c, q)
    p = player()
    if c == "search":
        q = (q or "").strip()
        if not q:
            raise ValueError("ne aranacak?")
        # Spotify varsa onda ara (kapaliysa acar — kullanici istedi); en ustteki sonucu calmayi da dener
        import os
        if os.path.exists("/Applications/Spotify.app"):
            subprocess.run(["open", "spotify:search:" + urllib.parse.quote(q)])
            played = False
            try:
                import time
                time.sleep(1.5)
                _osa(f'tell application "Spotify" to play track "spotify:search:{urllib.parse.quote(q)}"', timeout=8)
                played = True
            except Exception:
                pass
            return {"ok": True, "player": "Spotify", "searched": q, "played": played}
        subprocess.run(["open", "music://music.apple.com/search?term=" + urllib.parse.quote(q)])
        return {"ok": True, "player": "Music", "searched": q, "played": False}
    if not p:
        raise RuntimeError("Spotify ya da Müzik açık değil")
    verb = {"playpause": "playpause", "play": "play", "pause": "pause", "next": "next track", "previous": "previous track"}.get(c)
    if not verb:
        raise ValueError("bilinmeyen komut")
    _osa(f'tell application "{p}" to {verb}')
    return {"ok": True, "player": p}
