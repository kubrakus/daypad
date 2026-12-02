#!/bin/bash
# Daypad kurulumu — kişisel verin bu pakette YOK; her şey ilk açılışta senin bilgisayarında oluşturulur.
#   ./install.sh            -> ~/.daypad içine kurar, uygulamayı derler, sihirbazı açar
#   DAYPAD_HOME=/yol ./install.sh   -> farklı bir klasöre kur
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="${DAYPAD_HOME:-$HOME/.daypad}"
say(){ printf "\033[1m%s\033[0m\n" "$*"; }

[[ "$(uname)" == "Darwin" ]] || { echo "Daypad yalnızca macOS'ta çalışır."; exit 1; }
if ! xcode-select -p >/dev/null 2>&1; then
  say "Apple Komut Satırı Araçları gerekli (Python ve Swift derleyicisi). Kurulum penceresi açılıyor…"
  xcode-select --install || true
  echo "Kurulum bitince bu betiği yeniden çalıştır."; exit 1
fi
command -v swiftc >/dev/null || { echo "swiftc bulunamadı (Komut Satırı Araçları eksik)."; exit 1; }
PY=/usr/bin/python3
"$PY" -c 'import sys; assert sys.version_info >= (3, 9)' || { echo "Python 3.9+ gerekli."; exit 1; }

say "• Dosyalar kopyalanıyor → $DEST"
if [[ -d "$DEST" && "$SRC" != "$DEST" ]]; then
  BK="$DEST.yedek-$(date +%Y%m%d-%H%M%S)"; mv "$DEST" "$BK"; echo "  önceki kurulum yedeklendi: $BK (silinmedi)"
fi
if [[ "$SRC" != "$DEST" ]]; then mkdir -p "$DEST"; ditto "$SRC" "$DEST"; fi
chmod +x "$DEST/duzen.py" "$DEST/install-app.sh" "$DEST/uninstall.sh"

say "• Yardımcı araçlar derleniyor (metin çıkarma/OCR, uygulama ikonları, takvim)"
mkdir -p "$DEST/bin"
swiftc -O -o "$DEST/bin/textract" "$DEST/helpers/textract.swift" -framework PDFKit -framework Vision -framework AppKit
swiftc -O -o "$DEST/bin/appicon" "$DEST/helpers/appicon.swift" -framework AppKit
CAL="$DEST/bin/Daypad Takvim.app"; mkdir -p "$CAL/Contents/MacOS"
swiftc -O -o "$CAL/Contents/MacOS/calendar" "$DEST/helpers/calendar.swift" -framework EventKit
cp "$DEST/helpers/calendar-Info.plist" "$CAL/Contents/Info.plist"
codesign --force --sign - "$CAL" >/dev/null 2>&1 || true

say "• Komut satırı: daypad"
BIN="$HOME/.local/bin"; [[ -w /opt/homebrew/bin ]] && BIN=/opt/homebrew/bin
mkdir -p "$BIN"; ln -sf "$DEST/duzen.py" "$BIN/daypad"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "  Not: $BIN PATH'inde değil. ~/.zshrc'ye ekle: export PATH=\"$BIN:\$PATH\"";; esac

LOGIN="--no-login"
read -r -p "Daypad oturum açılışında arka planda başlasın mı? (⌥Space ile her an açılır) [E/h] " ans || ans=""
[[ "$ans" =~ ^[Hh] ]] || LOGIN=""
say "• Uygulama derleniyor → ~/Applications/Daypad.app"
"$DEST/install-app.sh" $LOGIN

say "✓ Kuruldu. Daypad açılıyor; ilk açılışta kurulum sihirbazı seni karşılayacak."
open -a "$HOME/Applications/Daypad.app"
