"""Tek seferlik yapay zekâ işleri: çeviri ve not düzenleme. Claude Code CLI araçsız çalışır; hiçbir yan etkisi yok,
sonuç kullanıcıya önizleme olarak döner — uygulamak/kaydetmek UI'da kullanıcının onayıyla olur."""
import json
import re
import subprocess

import duzen as D
import launcher as L

TR_SYS = ("You are a professional translator between Turkish and English for {context}. "
          "Translate the user's text into {target}. Preserve meaning, tone and intent exactly; keep it natural for "
          "workplace chat/e-mail. Do NOT translate code, commands, log lines, URLs, file paths, ticket keys, product or "
          "system names (Kubernetes, PostgreSQL, OpenSearch...). Keep formatting, line breaks, lists and @mentions. "
          "Output ONLY the translation, no quotes, no notes.")
POLISH = {"en": "Then lightly polish it into clear, friendly, professional English as a colleague would write it.",
          "tr": ""}

FMT_SYS = ("Sen bir not düzenleme asistanısın. Kullanıcının hızlıca yapıştırdığı/karaladığı notu, ANLAMINI ve BİLGİSİNİ "
           "KAYBETMEDEN okunaklı bir README/Markdown belgesine dönüştür: kısa bir başlık (# ...), gerekiyorsa 1-2 cümlelik "
           "özet, mantıklı bölümler (##), maddeler, adımlar için numaralı liste; komutları/kodları/yaml'ları uygun dil "
           "etiketli kod bloklarına (```bash, ```yaml ...) koy. Komut, değer, URL, isim gibi teknik içerikleri AYNEN koru, "
           "uydurma bilgi ekleme, hiçbir satırı silme. Token/şifre gibi gizli görünen değerleri olduğu gibi bırak. "
           "Notun dili neyse o dilde yaz. Sadece düzenlenmiş Markdown'ı döndür.")


def _run(system, prompt, model=None, timeout=120):
    import aiproviders as AP
    if AP.provider() != "claude-cli":
        # model verilmisse (ör. not duzenleme) ana model, yoksa hizli model
        return AP.complete(system, prompt, fast=not model)
    b = L.claude_bin()
    if not b:
        raise RuntimeError("Claude Code bulunamadı")
    st = D.load_settings().get("ai", {})
    args = [b, "-p", "--tools", "", "--no-session-persistence", "--strict-mcp-config", "--output-format", "json",
            "--system-prompt", system]
    m = model or st.get("fast_model") or "haiku"
    if m:
        args += ["--model", m]
    cwd = D.DATA_DIR / "ai-cwd"
    cwd.mkdir(parents=True, exist_ok=True)
    p = subprocess.run(args + [D.redact(prompt)], capture_output=True, text=True, timeout=timeout, cwd=str(cwd))
    try:
        d = json.loads(p.stdout)
    except ValueError:
        raise RuntimeError((p.stderr or p.stdout or "yapay zekâ hata verdi")[:300])
    if d.get("is_error"):
        raise RuntimeError(str(d.get("result"))[:300])
    return (d.get("result") or "").strip()


def detect(text):
    """Kaba dil tahmini: Türkçe harf/sözcük yoğunluğu."""
    t = (text or "").lower()
    tr_chars = sum(t.count(c) for c in "çğıöşü")
    tr_words = sum(1 for w in (" ve ", " bir ", " bu ", " için ", " ile ", " da ", " de ", " mi ", " değil", "yapı", "lar ", "ler ") if w in f" {t} ")
    return "tr" if tr_chars * 3 + tr_words * 4 > max(6, len(t) // 60) else "en"


def translate(text, to="auto", polish=False):
    text = (text or "").strip()
    if not text:
        raise ValueError("boş metin")
    src = detect(text)
    tgt = ("en" if src == "tr" else "tr") if to == "auto" else to
    target = "English" if tgt == "en" else "Turkish (Türkçe)"
    ctx = (D.load_settings().get("org") or {}).get("ai_context") or "a professional working with international colleagues"
    system = TR_SYS.format(target=target, context=ctx) + (" " + POLISH.get(tgt, "") if polish else "")
    return {"from": src, "to": tgt, "text": _run(system, text[:12000])}


def format_note(text):
    text = (text or "").strip()
    if not text:
        raise ValueError("boş not")
    return {"text": _run(FMT_SYS, text[:30000], model=D.load_settings().get("ai", {}).get("model") or "sonnet", timeout=180)}


def md2html(md):
    """Basit Markdown -> Apple Notes HTML (başlık, madde, numaralı liste, kod bloğu, kalın, satır içi kod)."""
    import html as H
    out, code, buf = [], False, []
    def inline(t):
        t = H.escape(t)
        t = re.sub(r"`([^`]+)`", r"<tt>\1</tt>", t)
        t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
        return t
    lst = None
    def close():
        nonlocal lst
        if lst:
            out.append(f"</{lst}>")
            lst = None
    for line in (md or "").split("\n"):
        if line.strip().startswith("```"):
            if code:
                out.append("<pre><tt>" + H.escape("\n".join(buf)) + "</tt></pre>")
                buf, code = [], False
            else:
                close()
                code = True
            continue
        if code:
            buf.append(line)
            continue
        m = re.match(r"^(#{1,3})\s+(.*)$", line)
        if m:
            close()
            tag = {1: "h1", 2: "h2", 3: "h3"}[len(m.group(1))]
            out.append(f"<{tag}>{inline(m.group(2))}</{tag}>")
            continue
        m = re.match(r"^\s*[-*•]\s+(.*)$", line)
        if m:
            if lst != "ul":
                close(); out.append("<ul>"); lst = "ul"
            out.append(f"<li>{inline(m.group(1))}</li>")
            continue
        m = re.match(r"^\s*\d+[.)]\s+(.*)$", line)
        if m:
            if lst != "ol":
                close(); out.append("<ol>"); lst = "ol"
            out.append(f"<li>{inline(m.group(1))}</li>")
            continue
        close()
        out.append(f"<div>{inline(line) or '<br>'}</div>")
    if code and buf:
        out.append("<pre><tt>" + H.escape("\n".join(buf)) + "</tt></pre>")
    close()
    return "".join(out)
