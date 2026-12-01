"""Yapay zeka saglayicilari — asistanin hangi modelle konusacagini secer.

Saglayicilar:
  claude-cli : bilgisayardaki Claude Code (claude komutu), anahtar gerekmez — launcher.py'de calisir
  anthropic  : Anthropic API (API anahtari)
  openai     : OpenAI API (API anahtari)
  gemini     : Google Gemini API (API anahtari)
  compat     : OpenAI uyumlu herhangi bir servis (adres + istege bagli anahtar):
               Ollama / LM Studio (yerel, internete cikmaz), OpenRouter, Groq, Mistral, Azure OpenAI ...

Kurallar:
  * API anahtarlari ayar dosyasinda DEGIL, macOS Anahtar Zinciri'nde durur; arayuze asla geri gonderilmez.
  * Giden her metin once D.redact() ile maskelenir (parola/token benzeri degerler -> [gizli]).
  * Yapay zekaya arac verilmez: dosya okuyamaz, komut calistiramaz; yalnizca metin uretir.
  * Ek paket yok: macOS'un kendi Python'u (3.9) ve urllib ile calisir.
"""
import json
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request

import duzen as D
import host as H

KEYCHAIN_SERVICE = "Daypad AI"
API_PROVIDERS = ("anthropic", "openai", "gemini", "compat")
PROVIDERS = ("claude-cli",) + API_PROVIDERS
NAMES = {"claude-cli": "Claude Code", "anthropic": "Anthropic API", "openai": "OpenAI", "gemini": "Google Gemini",
         "compat": "OpenAI uyumlu servis"}

ANTHROPIC_URL = "https://api.anthropic.com/v1"
ANTHROPIC_VERSION = "2026-10-21"
# Varsayilanlar: asistan sohbeti icin guncel Opus, kisa isler (eylem plani, klasor onerisi) icin guncel Haiku
ANTHROPIC_DEFAULT = {"model": "claude-opus-5-5", "fast": "claude-haiku-5-5"}
# Bu modellerde guvenlik reddinde istek ayni cagri icinde yedek modelde tekrar calisir (sunucu tarafi)
ANTHROPIC_FALLBACK_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5")
OPENAI_URL = "https://api.openai.com/v1"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"
COMPAT_PRESETS = [
    {"name": "Ollama (yerel)", "base_url": "http://localhost:11434/v1", "local": True},
    {"name": "LM Studio (yerel)", "base_url": "http://localhost:1234/v1", "local": True},
    {"name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1"},
    {"name": "Groq", "base_url": "https://api.groq.com/openai/v1"},
    {"name": "Mistral", "base_url": "https://api.mistral.ai/v1"},
]


class AIError(RuntimeError):
    pass


# ---------------------------------------------------------------- ayarlar

def settings():
    return D.load_settings().get("ai", {})


def provider():
    p = settings().get("provider") or "claude-cli"
    return p if p in PROVIDERS else "claude-cli"


def pconf(p=None):
    """Saglayiciya ozel ayarlar: model, fast (kisa isler icin model), base_url (compat)."""
    p = p or provider()
    c = dict((settings().get("providers") or {}).get(p) or {})
    if p == "anthropic":
        c.setdefault("model", "")
        c["model"] = c["model"] or ANTHROPIC_DEFAULT["model"]
        c["fast"] = c.get("fast") or ANTHROPIC_DEFAULT["fast"]
    return c


def _is_local(url):
    h = (urllib.parse.urlparse(url).hostname or "").lower()
    return h in ("localhost", "127.0.0.1", "::1")


def check_base_url(url):
    u = urllib.parse.urlparse(url or "")
    if u.scheme == "https" and u.hostname:
        return url.rstrip("/")
    if u.scheme == "http" and _is_local(url):
        return url.rstrip("/")  # yalnizca bu bilgisayardaki yerel model sunucusu icin http
    raise AIError("Adres https:// ile başlamalı (yalnızca bu bilgisayardaki yerel sunucular için http://localhost kullanılabilir)")


# ---------------------------------------------------------------- anahtarlar (macOS Anahtar Zinciri)

_KEY_RX = re.compile(r"[A-Za-z0-9_\-.:+/=]{8,512}")


def set_key(p, key):
    if p not in API_PROVIDERS:
        raise AIError("bu sağlayıcı anahtar kullanmıyor")
    key = (key or "").strip()
    if not _KEY_RX.fullmatch(key):
        raise AIError("Anahtar geçersiz görünüyor (boşluk ya da tırnak içermemeli)")
    # Anahtar komut satirina yazilmaz; macOS Anahtar Zinciri / Windows Kimlik Bilgisi Yoneticisi'nde durur
    try:
        return H.secret_set(KEYCHAIN_SERVICE, p, key, label=f"{KEYCHAIN_SERVICE} ({NAMES[p]})")
    except RuntimeError as e:
        raise AIError(str(e))


def get_key(p):
    return H.secret_get(KEYCHAIN_SERVICE, p).strip()


def del_key(p):
    return H.secret_delete(KEYCHAIN_SERVICE, p)


def has_key(p):
    return H.secret_exists(KEYCHAIN_SERVICE, p)


# ---------------------------------------------------------------- durum

def status():
    """Arayuz icin: secili saglayici, hazir mi, hangi model. Anahtarin kendisi ASLA donmez."""
    p = provider()
    c = pconf(p)
    out = {"provider": p, "name": NAMES[p], "model": c.get("model", ""), "fast": c.get("fast", ""),
           "base_url": c.get("base_url", ""), "keys": {k: has_key(k) for k in API_PROVIDERS},
           "presets": COMPAT_PRESETS, "providers": [{"id": k, "name": NAMES[k]} for k in PROVIDERS],
           "configured": {k: dict((settings().get("providers") or {}).get(k) or {}) for k in API_PROVIDERS}}
    if p == "compat":
        out["local"] = bool(c.get("base_url")) and _is_local(c["base_url"])
        out["ready"] = bool(c.get("base_url") and c.get("model"))
        out["reason"] = "" if out["ready"] else "Adres ve model seç"
    elif p in API_PROVIDERS:
        ok_key = out["keys"][p]
        out["ready"] = ok_key and bool(c.get("model"))
        out["reason"] = "" if out["ready"] else ("API anahtarı ekle" if not ok_key else "Model seç")
    return out


# ---------------------------------------------------------------- HTTP

def _post_stream(url, headers, body, timeout=180):
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers=dict({"Content-Type": "application/json", "User-Agent": "Daypad"}, **headers))
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise AIError(_http_msg(e))
    except urllib.error.URLError as e:
        raise AIError(f"Servise ulaşılamadı: {getattr(e, 'reason', e)}")


def _get_json(url, headers, timeout=20):
    req = urllib.request.Request(url, headers=dict({"User-Agent": "Daypad"}, **headers))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raise AIError(_http_msg(e))
    except urllib.error.URLError as e:
        raise AIError(f"Servise ulaşılamadı: {getattr(e, 'reason', e)}")


def _http_msg(e):
    try:
        j = json.loads(e.read().decode("utf-8", "replace"))
        if isinstance(j, list) and j:
            j = j[0]
        err = j.get("error") if isinstance(j, dict) else None
        detail = (err.get("message") if isinstance(err, dict) else err) or j.get("message") or ""
    except Exception:
        detail = ""
    base = {401: "API anahtarı geçersiz", 403: "Bu anahtarın yetkisi yok", 404: "Model ya da adres bulunamadı",
            429: "Kota ya da istek sınırı doldu, biraz sonra tekrar dene", 400: "İstek reddedildi"}.get(e.code, f"HTTP {e.code}")
    return f"{base}{': ' + str(detail)[:200] if detail else ''}"


def _sse(resp):
    """Server-Sent Events: her 'data:' satirindaki JSON'u verir."""
    for raw in resp:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            return
        try:
            yield json.loads(payload)
        except ValueError:
            continue


# ---------------------------------------------------------------- saglayicilar (metin akisi)

def _anthropic(system, prompt, model, key):
    headers = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
    body = {"model": model, "max_tokens": 16000, "stream": True, "system": system,
            "messages": [{"role": "user", "content": prompt}]}
    if model in ANTHROPIC_FALLBACK_MODELS:
        headers["anthropic-beta"] = "server-side-fallback-2026-07-01"
        body["fallbacks"] = "default"
    with _post_stream(ANTHROPIC_URL + "/messages", headers, body) as r:
        for ev in _sse(r):
            t = ev.get("type")
            if t == "content_block_delta" and (ev.get("delta") or {}).get("type") == "text_delta":
                yield ev["delta"].get("text", "")
            elif t == "message_delta" and (ev.get("delta") or {}).get("stop_reason") == "refusal":
                raise AIError("Model bu isteği yanıtlamayı reddetti")
            elif t == "error":
                raise AIError(str((ev.get("error") or {}).get("message") or "Anthropic hata verdi")[:300])


def _openai_like(base, system, prompt, model, key):
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    body = {"model": model, "stream": True,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    with _post_stream(base + "/chat/completions", headers, body) as r:
        for ev in _sse(r):
            if ev.get("error"):
                raise AIError(str((ev["error"] or {}).get("message") if isinstance(ev["error"], dict) else ev["error"])[:300])
            for ch in ev.get("choices") or []:
                txt = (ch.get("delta") or {}).get("content")
                if txt:
                    yield txt


def _gemini(system, prompt, model, key):
    url = f"{GEMINI_URL}/models/{urllib.parse.quote(model)}:streamGenerateContent?alt=sse"
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    with _post_stream(url, {"x-goog-api-key": key}, body) as r:
        for ev in _sse(r):
            for cand in ev.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    if part.get("text"):
                        yield part["text"]
            if (ev.get("promptFeedback") or {}).get("blockReason"):
                raise AIError("Model bu isteği yanıtlamayı reddetti")


def _iter(system, prompt, fast=False, p=None):
    p = p or provider()
    if p not in API_PROVIDERS:
        raise AIError("Bu işlev yalnızca API sağlayıcıları içindir")
    c = pconf(p)
    model = (c.get("fast") if fast else "") or c.get("model")
    if not model:
        raise AIError(f"{NAMES[p]} için model seçilmedi (Bağlantılar › Yapay zekâ)")
    system, prompt = D.redact(system), D.redact(prompt)
    if p == "compat":
        if not c.get("base_url"):
            raise AIError("Servis adresi girilmedi (Bağlantılar › Yapay zekâ)")
        return _openai_like(check_base_url(c["base_url"]), system, prompt, model, get_key(p))
    key = get_key(p)
    if not key:
        raise AIError(f"{NAMES[p]} için API anahtarı eklenmedi (Bağlantılar › Yapay zekâ)")
    if p == "anthropic":
        return _anthropic(system, prompt, model, key)
    if p == "openai":
        return _openai_like(OPENAI_URL, system, prompt, model, key)
    return _gemini(system, prompt, model, key)


def stream(system, prompt, write, fast=False):
    """Asistan sohbeti: metni parca parca write({'t':'d','x':...}) ile akitir (launcher.ai_stream ile ayni bicim)."""
    try:
        for piece in _iter(system, prompt, fast=fast):
            write({"t": "d", "x": piece})
    except AIError as e:
        write({"t": "err", "x": str(e)})
    except Exception as e:  # ag kopmasi vb.
        write({"t": "err", "x": f"Yapay zekâ hatası: {str(e)[:200]}"})
    write({"t": "end"})


def complete(system, prompt, fast=True):
    """Tek seferlik isler (eylem plani, klasor onerisi, ceviri): tum metni dondurur."""
    return "".join(_iter(system, prompt, fast=fast)).strip()


# ---------------------------------------------------------------- model listesi / deneme

def list_models(p, base_url=None):
    if p == "anthropic":
        key = get_key(p) or ""
        d = _get_json(ANTHROPIC_URL + "/models?limit=100", {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION})
        return [m["id"] for m in d.get("data", []) if m.get("id")]
    if p == "gemini":
        d = _get_json(GEMINI_URL + "/models?pageSize=200", {"x-goog-api-key": get_key(p) or ""})
        return [m["name"].split("/", 1)[-1] for m in d.get("models", [])
                if "generateContent" in (m.get("supportedGenerationMethods") or []) and m.get("name")]
    if p in ("openai", "compat"):
        base = OPENAI_URL if p == "openai" else check_base_url(base_url or pconf(p).get("base_url"))
        key = get_key(p)
        d = _get_json(base + "/models", {"Authorization": f"Bearer {key}"} if key else {})
        return sorted(m["id"] for m in d.get("data", []) if m.get("id"))
    raise AIError("bilinmeyen sağlayıcı")


def test(p=None):
    """Kisa bir deneme istegi: baglanti, anahtar ve model dogru mu?"""
    txt = "".join(_iter("Yalnızca 'tamam' yaz.", "Bağlantı denemesi.", fast=False, p=p or provider()))
    return {"ok": True, "reply": txt.strip()[:80]}
