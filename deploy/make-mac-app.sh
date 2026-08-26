#!/bin/bash
# Builds "Sky's first comment.app" and zips it for handing to someone.
#
#   bash deploy/make-mac-app.sh
#
# The version is read out of firstment.py - it is written in exactly one place,
# so the app, the About line and the zip filename cannot drift apart.
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

VERSION=$(python3 -c "import re,io;print(re.search(r'__version__ = \"([^\"]+)\"', io.open('firstment.py',encoding='utf-8').read()).group(1))")
NAME="Sky's first comment"
APP="build/$NAME.app"

echo "building $NAME $VERSION"
rm -rf build && mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>$NAME</string>
  <key>CFBundleDisplayName</key><string>$NAME</string>
  <key>CFBundleIdentifier</key><string>app.skyfirstcomment.launcher</string>
  <key>CFBundleExecutable</key><string>launcher</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>10.15</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST

cat > "$APP/Contents/MacOS/launcher" <<'LAUNCH'
#!/bin/bash
# open -a takes the path as an argument, so apostrophes and spaces in the app
# name are handled by the OS instead of by shell or AppleScript quoting.
RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
exec open -a Terminal "$RES/run.sh"
LAUNCH
chmod +x "$APP/Contents/MacOS/launcher"

cp firstment.py run.sh "$APP/Contents/Resources/"
cp deploy/AppIcon.icns "$APP/Contents/Resources/AppIcon.icns"
chmod +x "$APP/Contents/Resources/run.sh"

codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || echo "  (not signed - fine, it still runs)"

mkdir -p dist
ZIP="$ROOT/dist/SkysFirstComment-$VERSION-mac.zip"
rm -f "$ZIP"
( cd build && zip -qr "$ZIP" "$NAME.app" -x "*.DS_Store" )
rm -rf build

echo "wrote dist/SkysFirstComment-$VERSION-mac.zip"
