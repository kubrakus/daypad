"""Kod blokları (snippet) — sık kullanılan komutlar/bloklar. Yerel dosya: DATA_DIR/snippets.json.
Notlardan aday çıkarma sadece ÖNERİR; eklemek kullanıcının seçip onaylamasıyla olur."""
import json
import re
import time
import uuid

import duzen as D

FILE = D.DATA_DIR / "snippets.json"
_CMDS = (r"kubectl|k|helm|git|docker|podman|ssh|scp|rsync|curl|wget|vault|consul|"
         r"export|source|systemctl|journalctl|oc|aws|gcloud|az|openstack|terraform|ansible(?:-playbook)?|python3?|pip3?|brew|"
         r"npm|yarn|make|jq|yq|grep|find|awk|sed|tar|openssl|psql|mysql|mongosh?|redis-cli|kafka-[\w-]+|etcdctl|"
         r"velero|kubectx|kubens|k9s|stern|flux|kustomize|nc|dig|nslookup|lsof|ps|kill|tail|cat|ls|cd|mkdir|chmod|chown|ln")
CMD_RE = re.compile(r"^\s*(?:\$\s+)?((?:sudo\s+)?(?:" + _CMDS + r")\b.+)$")


def load():
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"items": []}


def save(items):
    clean = []
    for it in items[:2000]:
        cmd = str(it.get("cmd", "")).rstrip()
        if not cmd:
            continue
        clean.append({"id": it.get("id") or uuid.uuid4().hex[:10], "name": str(it.get("name") or cmd.split("\n")[0][:60])[:120],
                      "cmd": cmd[:20000], "lang": str(it.get("lang") or "bash")[:20], "tags": str(it.get("tags") or "")[:200],
                      "uses": int(it.get("uses") or 0), "src": str(it.get("src") or "")[:40], "t": it.get("t") or time.time()})
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"items": clean}, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(FILE)
    return {"items": clean}


def bump(sid):
    d = load()
    for it in d["items"]:
        if it["id"] == sid:
            it["uses"] = it.get("uses", 0) + 1
    return save(d["items"])


def _looks_secret(s):
    return bool(re.search(r"(password|passwd|secret|token|api[_-]?key)\s*[=:]\s*\S{6,}|\b[A-Za-z0-9+/_-]{32,}\b", s, re.I))


def harvest(notes_text_by_title, limit=80):
    """Notlardaki komut satırları ve ``` bloklarından aday çıkar (gizli değer içerenleri atla)."""
    have = {it["cmd"].strip() for it in load()["items"]}
    seen, out = set(), []
    for title, text in notes_text_by_title:
        text = text or ""
        for blk in re.findall(r"```(\w*)\n(.*?)```", text, re.S):
            cmd = blk[1].strip()
            if cmd and cmd not in seen and cmd not in have and not _looks_secret(cmd) and len(cmd) < 4000:
                seen.add(cmd)
                out.append({"name": cmd.split("\n")[0][:60], "cmd": cmd, "lang": blk[0] or "bash", "from": title})
        lines, acc = [], ""
        for ln in text.splitlines():  # '\' ile devam eden komutlari birlestir
            acc = (acc + "\n" + ln) if acc else ln
            if not ln.rstrip().endswith("\\"):
                lines.append(acc)
                acc = ""
        if acc:
            lines.append(acc)
        for line in lines:
            m = CMD_RE.match(line.split("\n")[0]) and re.match(r"^\s*(?:\$\s+)?(.+)$", line, re.S)
            if not m:
                continue
            cmd = m.group(1).strip()
            if len(cmd) < 8 or cmd in seen or cmd in have or _looks_secret(cmd) or cmd.startswith(("cd ", "ls", "cat ")) and len(cmd) < 25:
                continue
            seen.add(cmd)
            out.append({"name": " ".join(cmd.split()[:3])[:60], "cmd": cmd, "lang": "bash", "from": title})
        if len(out) >= limit:
            break
    return out[:limit]
