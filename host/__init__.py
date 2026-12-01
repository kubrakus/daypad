"""Isletim sistemi katmani — Daypad'in macOS / Windows'a ozel isleri burada toplanir.

Kodun geri kalani yalnizca bu arayuzu kullanir:
    open_path(p)            dosya/klasoru varsayilan uygulamada ac
    reveal(p)               Finder / Explorer'da goster
    open_url(u)             adresi (http, slack:, spotify: ...) ac
    open_app(path_or_name)  uygulamayi ac
    notify(title, text, sound=False)
    secret_get/set/delete(service, account)   Anahtar Zinciri / Windows Kimlik Bilgisi Yoneticisi
    installed_apps()        [{"name","path","uses"}]
    app_installed(name)     ör. "Slack", "Spotify"
    app_icon(path, out, size) -> bool
    backup_exclude(path)    Time Machine'den haric tut (Windows: yok)
    open_settings(pane)     sistem ayarlarinin ilgili bolumu
    spawn_terminal(cwd, env, cols, rows) -> Pty (read/write/resize/kill/reap/cwd)
    user_full_name()        hesaptaki gorunen ad (karsilama icin)
    Vault(store, volname)   kasa: exists/mounted/create/unlock/lock/chpass (Mac: disk imaji, Windows: Daypad kasasi)
    CAPS                    bu platformda hangi ozellikler var (Apple Notlar, Mail, iTerm ...)
"""
import sys

if sys.platform == "darwin":
    from .mac import *  # noqa: F401,F403
    from .mac import CAPS, NAME  # noqa: F401
elif sys.platform == "win32":
    from .win import *  # noqa: F401,F403
    from .win import CAPS, NAME  # noqa: F401
else:
    from .linux import *  # noqa: F401,F403
    from .linux import CAPS, NAME  # noqa: F401
