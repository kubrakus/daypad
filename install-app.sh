#!/bin/bash
# Daypad.app'i derler, ~/Applications'a kurar ve oturum açılışında arka planda başlatan LaunchAgent'ı yükler.
#   ./install-app.sh            -> kur / güncelle
#   ./install-app.sh --no-login -> oturum açılışında başlatma (LaunchAgent kurma)
#   ./install-app.sh --uninstall-login -> sadece LaunchAgent'ı kaldır (uygulamaya dokunmaz)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/Applications/Daypad.app"
LABEL="com.daypad.app"
OLD_APP="$HOME/Applications/Duzen.app"; OLD_LABEL="com.duzen.app"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
BUILD="$(mktemp -d "${TMPDIR:-/tmp}/daypad-build.XXXXXX")"

if [[ "${1:-}" == "--uninstall-login" ]]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  [[ -f "$PLIST" ]] && mv "$PLIST" "$PLIST.disabled" && echo "LaunchAgent devre dışı: $PLIST.disabled"
  exit 0
fi

echo "• derleniyor…"
swiftc -O -o "$BUILD/Daypad" "$HERE/helpers/app.swift" -framework AppKit -framework WebKit -framework Carbon

echo "• ikon…"
cp "$HERE/helpers/daypad-icon.png" "$BUILD/icon.png"   # varsayilan ikon: kurbaga (avatar secilince uygulama kendisi degistirir)
mkdir -p "$BUILD/Daypad.iconset"
for s in 16 32 128 256 512; do
  sips -z $s $s "$BUILD/icon.png" --out "$BUILD/Daypad.iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$BUILD/icon.png" --out "$BUILD/Daypad.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$BUILD/Daypad.iconset" -o "$BUILD/Daypad.icns"

echo "• paket…"
STAGE="$BUILD/Daypad.app"
mkdir -p "$STAGE/Contents/MacOS" "$STAGE/Contents/Resources"
cp "$BUILD/Daypad" "$STAGE/Contents/MacOS/Daypad"
cp "$BUILD/Daypad.icns" "$STAGE/Contents/Resources/Daypad.icns"
cat > "$STAGE/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Daypad</string>
  <key>CFBundleDisplayName</key><string>Daypad</string>
  <key>CFBundleIdentifier</key><string>com.daypad.app</string>
  <key>CFBundleExecutable</key><string>Daypad</string>
  <key>CFBundleIconFile</key><string>Daypad</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>NSHumanReadableCopyright</key><string>© 2026 Kübra Kuş · Apache 2.0</string>
  <key>CFBundleVersion</key><string>$(date +%Y%m%d%H%M)</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
  <key>DaypadAppDir</key><string>$HERE</string>
</dict></plist>
EOF
codesign --force --sign - "$STAGE" >/dev/null 2>&1

mkdir -p "$HOME/Applications"
# eski adla (Duzen) kuruluysa: kapat, oturum ajanini devre disi birak, uygulamayi Cop'e tasi (geri alinabilir)
if [[ -d "$OLD_APP" ]]; then
  osascript -e 'tell application id "com.duzen.app" to quit' >/dev/null 2>&1 || true; sleep 1
  launchctl bootout "gui/$(id -u)/$OLD_LABEL" 2>/dev/null || true
  [[ -f "$HOME/Library/LaunchAgents/$OLD_LABEL.plist" ]] && mv "$HOME/Library/LaunchAgents/$OLD_LABEL.plist" "$HOME/Library/LaunchAgents/$OLD_LABEL.plist.disabled"
  mv "$OLD_APP" "$HOME/.Trash/Duzen-$(date +%Y%m%d-%H%M%S).app" && echo "• eski Duzen.app Çöp'e taşındı (geri alınabilir)"
fi
if pgrep -f "$APP/Contents/MacOS/Daypad" >/dev/null; then
  osascript -e 'tell application id "com.daypad.app" to quit' >/dev/null 2>&1 || true
  sleep 1
fi
if [[ -d "$APP" ]]; then mv "$APP" "$BUILD/Daypad.app.old"; fi   # eski sürüm geçici klasöre taşınır, silinmez
ditto "$STAGE" "$APP"
echo "✓ $APP"

if [[ "${1:-}" != "--no-login" ]]; then
  mkdir -p "$HOME/Library/LaunchAgents"
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>/usr/bin/open</string><string>-g</string><string>-a</string><string>$APP</string><string>--args</string><string>--background</string></array>
  <key>RunAtLoad</key><true/>
  <key>ProcessType</key><string>Interactive</string>
</dict></plist>
EOF
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
  echo "✓ oturum açılışında arka planda başlar ($PLIST)"
fi
echo "Kısayol: ⌥Space (Daypad'i göster/gizle). Dock'a sabitlemek için: Dock'taki ikona sağ tık › Seçenekler › Dock'ta Tut"
