#!/bin/sh
# 构建 macOS 启动器版 Clipora.app（视频录制为静音；系统声音/麦克风采集暂未移植）。
# 用法：在仓库根目录执行  sh scripts/build_mac_app.sh
set -eu

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/dist/Clipora.app"
ICON_SRC="$ROOT/assets/clipora.png"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

# 启动器：相对项目根目录定位 .venv 与 src/main.py。
cat > "$APP/Contents/MacOS/Clipora" <<'LAUNCHER'
#!/bin/sh
HERE="$(cd "$(dirname "$0")" && pwd)"
BUNDLE_DIR="$HERE"
for _ in 1 2 3 4 5 6; do
    if [ -x "$BUNDLE_DIR/.venv/bin/python" ] && [ -f "$BUNDLE_DIR/src/main.py" ]; then
        break
    fi
    BUNDLE_DIR="$(cd "$BUNDLE_DIR/.." && pwd)"
done
PYTHON="$BUNDLE_DIR/.venv/bin/python"
MAIN="$BUNDLE_DIR/src/main.py"
if [ ! -x "$PYTHON" ] || [ ! -f "$MAIN" ]; then
    echo "[Clipora] 未找到虚拟环境或入口脚本，请先在项目根目录创建 .venv 并安装依赖。" >&2
    exit 1
fi
exec "$PYTHON" "$MAIN" "$@"
LAUNCHER
chmod +x "$APP/Contents/MacOS/Clipora"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key><string>拾光 Clipora</string>
    <key>CFBundleDisplayName</key><string>拾光 Clipora</string>
    <key>CFBundleIdentifier</key><string>org.prismor.clipora.mac</string>
    <key>CFBundleVersion</key><string>1.0.0</string>
    <key>CFBundleShortVersionString</key><string>1.0.0</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleExecutable</key><string>Clipora</string>
    <key>CFBundleIconFile</key><string>clipora</string>
    <key>LSMinimumSystemVersion</key><string>12.0</string>
    <key>NSHighResolutionCapable</key><true/>
    <key>LSUIElement</key><true/>
    <key>NSAppleEventsUsageDescription</key><string>用于把剪贴板历史内容粘贴到当前前台应用。</string>
</dict>
</plist>
PLIST

if [ -f "$ICON_SRC" ]; then
    ICONSET="$(mktemp -d)/clipora.iconset"
    mkdir -p "$ICONSET"
    sips -z 16 16 "$ICON_SRC" --out "$ICONSET/icon_16x16.png" >/dev/null
    sips -z 32 32 "$ICON_SRC" --out "$ICONSET/icon_16x16@2x.png" >/dev/null
    sips -z 32 32 "$ICON_SRC" --out "$ICONSET/icon_32x32.png" >/dev/null
    sips -z 64 64 "$ICON_SRC" --out "$ICONSET/icon_32x32@2x.png" >/dev/null
    sips -z 128 128 "$ICON_SRC" --out "$ICONSET/icon_128x128.png" >/dev/null
    sips -z 256 256 "$ICON_SRC" --out "$ICONSET/icon_128x128@2x.png" >/dev/null
    sips -z 256 256 "$ICON_SRC" --out "$ICONSET/icon_256x256.png" >/dev/null
    sips -z 512 512 "$ICON_SRC" --out "$ICONSET/icon_256x256@2x.png" >/dev/null
    sips -z 512 512 "$ICON_SRC" --out "$ICONSET/icon_512x512.png" >/dev/null
    sips -z 1024 1024 "$ICON_SRC" --out "$ICONSET/icon_512x512@2x.png" >/dev/null
    iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/clipora.icns"
    rm -rf "$(dirname "$ICONSET")"
fi

echo "Built $APP"
