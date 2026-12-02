#!/bin/bash
# Daypad'i kaldırır (macOS). Hiçbir şeyi kalıcı silmez:
#   • uygulama, arka plan başlatıcısı ve kurulum klasörü → Çöp Sepeti (geri alınabilir)
#   • ayarlar → soruya göre yerinde kalır ya da "Daypad.yedek-<tarih>" adıyla yanına taşınır
#   • Daypad klasöründeki dosyalar, notlar ve kasa → HİÇ dokunulmaz
#   DAYPAD_HOME=/yol ./uninstall.sh   -> farklı bir klasöre kurduysan
set -uo pipefail
DEST="${DAYPAD_HOME:-$HOME/.daypad}"
APP="$HOME/Applications/Daypad.app"
LABEL="com.daypad.app"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DATA="$HOME/Library/Application Support/Daypad"
TRASH="$HOME/.Trash"
STAMP="$(date +%Y%m%d-%H%M%S)"
say(){ printf "\033[1m%s\033[0m\n" "$*"; }
to_trash(){  # aynı adla çöpte bir şey varsa tarih ekler; asla üstüne yazmaz
  local src="$1" name; name="$(basename "$src")"
  [[ -e "$TRASH/$name" ]] && name="$name $STAMP"
  mv "$src" "$TRASH/$name" && echo "  Çöp Sepeti'ne taşındı: $src"
}

[[ "$(uname)" == "Darwin" ]] || { echo "Bu betik macOS içindir. Windows'ta: Ayarlar › Uygulamalar › Daypad › Kaldır."; exit 1; }

say "Daypad kaldırılacak:"
echo "  • uygulama ($APP) ve oturum açılışında başlatma → Çöp Sepeti"
[[ -d "$DEST" ]] && echo "  • kurulum klasörü ($DEST) → Çöp Sepeti"
echo "  • Daypad klasöründeki dosyaların, notların ve kasan olduğu gibi kalır"
read -r -p "Devam edelim mi? [e/H] " ok || ok=""
[[ "$ok" =~ ^[EeYy] ]] || { echo "Vazgeçildi, hiçbir şey değişmedi."; exit 0; }

say "• Daypad kapatılıyor"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
osascript -e 'tell application "Daypad" to quit' 2>/dev/null || true
sleep 1

[[ -f "$PLIST" ]] && to_trash "$PLIST"
[[ -d "$APP" ]] && to_trash "$APP"
for b in "$HOME/.local/bin/daypad" "/opt/homebrew/bin/daypad"; do  # yalnızca bizim bağlantımızsa
  if [[ -L "$b" && "$(readlink "$b")" == "$DEST/"* ]]; then unlink "$b" && echo "  komut bağlantısı kaldırıldı: $b"; fi
done
if [[ -d "$DEST" && "$DEST" != "$HOME" ]]; then to_trash "$DEST"; fi

if [[ -d "$DATA" ]]; then
  echo
  echo "Ayarlarını da sıfırlayalım mı?"
  echo "  Evet : ayarlar silinmez, \"Daypad.yedek-$STAMP\" adıyla yanına taşınır; yeniden kurunca karşılama sihirbazı baştan açılır."
  echo "  Hayır: ayarlar yerinde kalır; yeniden kurunca kaldığın yerden devam edersin."
  read -r -p "Sıfırlansın mı? [e/H] " rs || rs=""
  if [[ "$rs" =~ ^[EeYy] ]]; then
    mv "$DATA" "$DATA.yedek-$STAMP" && echo "  ayarlar yedeklendi: $DATA.yedek-$STAMP"
  fi
fi
echo
say "✓ Daypad kaldırıldı. Çöp Sepeti'ni boşaltana kadar her şey geri alınabilir."
echo "  Anahtar Zinciri'ndeki Daypad kayıtları (bağlantı anahtarları) yerinde duruyor; istersen Anahtar Zinciri Erişimi'nden \"Daypad\" diye arayıp kaldırabilirsin."
