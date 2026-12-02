#!/bin/bash
# Daypad.dmg derler: Python + kod gomulu, kullanicinin bilgisayarinda derleme ya da Komut Satiri Araclari gerekmez.
# GitHub Actions'ta (macos-latest, Apple cipli) calisir; yerelde de calistirilabilir (Python 3.9+ ve PyInstaller gerekir).
#   packaging/macos/build.sh            -> packaging/macos/Output/Daypad.dmg
#   DAYPAD_VERSION=0.1.0 packaging/macos/build.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="$ROOT/packaging/macos/Output"
# ara dosyalar gecici klasorde: proje klasorunde ikinci bir Daypad.app kalip Spotlight/Launchpad'de gorunmesin
WORK="$(mktemp -d "${TMPDIR:-/tmp}/daypad-dmg.XXXXXX")"
VERSION="${DAYPAD_VERSION:-0.1.0}"
TARGET="$(uname -m)-apple-macos12.0"   # LSMinimumSystemVersion ile ayni
PY="${PYTHON:-python3}"

# onceki derleme ciktilari silinmez, yanina tasinir
if [[ -e "$OUT" ]]; then mv "$OUT" "$OUT.eski-$(date +%Y%m%d-%H%M%S)"; fi
mkdir -p "$OUT"
cd "$ROOT"

echo "• Python sunucusu paketleniyor (PyInstaller)"
"$PY" -m PyInstaller --noconfirm --clean --name daypad-server --paths . \
  --distpath "$WORK/dist" --workpath "$WORK/pyi" --specpath "$WORK" \
  --collect-submodules host \
  --add-data "$ROOT/ui:ui" --add-data "$ROOT/rules.default.json:." --add-data "$ROOT/edition.json:." \
  --add-data "$ROOT/LICENSE:." --add-data "$ROOT/NOTICE:." --add-data "$ROOT/THIRD_PARTY_NOTICES.txt:." \
  packaging/macos/server_main.py
SRV="$WORK/dist/daypad-server"
INT="$SRV/_internal"   # duzen.APP_DIR burasi olur (ui/, bin/ burada aranir)

echo "• Yardımcı araçlar derleniyor (metin çıkarma/OCR, uygulama ikonları, takvim)"
mkdir -p "$INT/bin"
swiftc -O -target "$TARGET" -o "$INT/bin/textract" helpers/textract.swift -framework PDFKit -framework Vision -framework AppKit
swiftc -O -target "$TARGET" -o "$INT/bin/appicon" helpers/appicon.swift -framework AppKit
CAL="$INT/bin/Daypad Takvim.app"; mkdir -p "$CAL/Contents/MacOS"
swiftc -O -target "$TARGET" -o "$CAL/Contents/MacOS/calendar" helpers/calendar.swift -framework EventKit
cp helpers/calendar-Info.plist "$CAL/Contents/Info.plist"

echo "• Uygulama kabuğu derleniyor"
swiftc -O -target "$TARGET" -o "$WORK/Daypad" helpers/app.swift -framework AppKit -framework WebKit -framework Carbon
cp helpers/daypad-icon.png "$WORK/icon.png"   # varsayilan ikon: kurbaga (avatar secilince uygulama kendisi degistirir)
mkdir -p "$WORK/Daypad.iconset"
for s in 16 32 128 256 512; do
  sips -z $s $s "$WORK/icon.png" --out "$WORK/Daypad.iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$WORK/icon.png" --out "$WORK/Daypad.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$WORK/Daypad.iconset" -o "$WORK/Daypad.icns"

APP="$WORK/stage/Daypad.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$WORK/Daypad" "$APP/Contents/MacOS/Daypad"
cp "$WORK/Daypad.icns" "$APP/Contents/Resources/Daypad.icns"
ditto "$SRV" "$APP/Contents/Resources/server"
cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Daypad</string>
  <key>CFBundleDisplayName</key><string>Daypad</string>
  <key>CFBundleIdentifier</key><string>com.daypad.app</string>
  <key>CFBundleExecutable</key><string>Daypad</string>
  <key>CFBundleIconFile</key><string>Daypad</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>NSHumanReadableCopyright</key><string>© 2026 Kübra Kuş · Apache 2.0</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
EOF

echo "• İmzalanıyor (ad-hoc; Apple Developer kimliği yok)"
codesign --force --sign - "$APP/Contents/Resources/server/_internal/bin/Daypad Takvim.app"
codesign --force --sign - "$APP/Contents/Resources/server/_internal/bin/textract" "$APP/Contents/Resources/server/_internal/bin/appicon"
codesign --force --sign - "$APP"
codesign --verify --strict "$APP"

echo "• DMG oluşturuluyor"
ln -s /Applications "$WORK/stage/Applications"
hdiutil create -volname "Daypad" -srcfolder "$WORK/stage" -ov -format UDZO "$OUT/Daypad.dmg" >/dev/null
echo "✓ $OUT/Daypad.dmg"
