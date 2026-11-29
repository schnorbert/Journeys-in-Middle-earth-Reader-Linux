#!/usr/bin/env bash
set -euo pipefail

# Build a Debian/Ubuntu/Mint .deb package bundling jime_reader + offline Piper TTS + voice model,
# declaring native system dependencies (tesseract-ocr, python3-gi, GTK, PipeWire/GStreamer, scrot).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

VERSION="${VERSION:-$(python3 -c 'import re, pathlib; m = re.search(r"__version__\s*=\s*\"([^\"]+)\"", pathlib.Path("'"${REPO_ROOT}/jime_reader/__init__.py"'").read_text()); print(m.group(1))')}"
ARCH="${ARCH:-$(uname -m)}"
case "$ARCH" in
  x86_64)  DEB_ARCH="amd64"; PIPER_ARCH="x86_64" ;;
  aarch64) DEB_ARCH="arm64"; PIPER_ARCH="aarch64" ;;
  *)
    echo "Unsupported architecture for .deb build: $ARCH" >&2
    exit 1
    ;;
esac

PIPER_VERSION="${PIPER_VERSION:-2023.11.14-2}"
VOICE_NAME="${VOICE_NAME:-en_GB-alan-medium}"
VOICE_URL_PATH="${VOICE_URL_PATH:-en/en_GB/alan/medium}"

CACHE_DIR="${REPO_ROOT}/build/appimage/cache"
STAGE_DIR="${REPO_ROOT}/build/deb/jime-reader_${VERSION}_${DEB_ARCH}"
DIST_DIR="${REPO_ROOT}/dist"
OUT_DEB="${DIST_DIR}/jime-reader_${VERSION}_${DEB_ARCH}.deb"

rm -rf "$STAGE_DIR"
mkdir -p \
  "${STAGE_DIR}/DEBIAN" \
  "${STAGE_DIR}/usr/bin" \
  "${STAGE_DIR}/usr/lib/jime-reader/models" \
  "${STAGE_DIR}/usr/share/applications" \
  "${STAGE_DIR}/usr/share/icons/hicolor/scalable/apps" \
  "${STAGE_DIR}/usr/share/doc/jime-reader" \
  "$CACHE_DIR" \
  "$DIST_DIR"

echo "==> 1/4 Copying Python package, launcher, icon, desktop entry, and licenses"
cp -r "${REPO_ROOT}/jime_reader" "${STAGE_DIR}/usr/lib/jime-reader/"
find "${STAGE_DIR}/usr/lib/jime-reader" -name "__pycache__" -type d -exec rm -rf {} +

cat > "${STAGE_DIR}/usr/bin/jime-reader" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export JIME_PIPER_BIN="/usr/lib/jime-reader/piper/piper"
export JIME_PIPER_MODEL="/usr/lib/jime-reader/models/${VOICE_NAME}.onnx"
export PYTHONPATH="/usr/lib/jime-reader\${PYTHONPATH:+:\${PYTHONPATH}}"
if [[ "\$#" -eq 0 && -n "\${WAYLAND_DISPLAY:-}\${DISPLAY:-}" ]]; then
  exec python3 -m jime_reader --gui
fi
exec python3 -m jime_reader "\$@"
EOF
chmod 0755 "${STAGE_DIR}/usr/bin/jime-reader"

cp "${REPO_ROOT}/packaging/appimage/jime-reader.desktop" "${STAGE_DIR}/usr/share/applications/jime-reader.desktop"
cp "${REPO_ROOT}/packaging/appimage/jime-reader.svg" "${STAGE_DIR}/usr/share/icons/hicolor/scalable/apps/jime-reader.svg"
cp "${REPO_ROOT}/LICENSE" "${STAGE_DIR}/usr/share/doc/jime-reader/LICENSE"
cp "${REPO_ROOT}/THIRD_PARTY_LICENSES.md" "${STAGE_DIR}/usr/share/doc/jime-reader/THIRD_PARTY_LICENSES.md"

echo "==> 2/4 Bundling standalone Piper TTS (${PIPER_VERSION}, ${PIPER_ARCH})"
PIPER_TAR="${CACHE_DIR}/piper_linux_${PIPER_ARCH}_${PIPER_VERSION}.tar.gz"
if [[ ! -f "$PIPER_TAR" ]]; then
  curl -fL \
    "https://github.com/rhasspy/piper/releases/download/${PIPER_VERSION}/piper_linux_${PIPER_ARCH}.tar.gz" \
    -o "$PIPER_TAR"
fi
tar -xzf "$PIPER_TAR" -C "${STAGE_DIR}/usr/lib/jime-reader"
chmod 0755 "${STAGE_DIR}/usr/lib/jime-reader/piper/piper"

echo "==> 3/4 Bundling offline voice model (${VOICE_NAME})"
VOICE_ONNX="${CACHE_DIR}/${VOICE_NAME}.onnx"
VOICE_JSON="${CACHE_DIR}/${VOICE_NAME}.onnx.json"
VOICE_BASE_URL="https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/${VOICE_URL_PATH}"
if [[ ! -f "$VOICE_ONNX" ]]; then
  curl -fL "${VOICE_BASE_URL}/${VOICE_NAME}.onnx" -o "$VOICE_ONNX"
fi
if [[ ! -f "$VOICE_JSON" ]]; then
  curl -fL "${VOICE_BASE_URL}/${VOICE_NAME}.onnx.json" -o "$VOICE_JSON"
fi
cp "$VOICE_ONNX" "${STAGE_DIR}/usr/lib/jime-reader/models/${VOICE_NAME}.onnx"
cp "$VOICE_JSON" "${STAGE_DIR}/usr/lib/jime-reader/models/${VOICE_NAME}.onnx.json"

INSTALLED_KB="$(du -sk "$STAGE_DIR" | awk '{print $1}')"

cat > "${STAGE_DIR}/DEBIAN/control" <<EOF
Package: jime-reader
Version: ${VERSION}
Section: games
Priority: optional
Architecture: ${DEB_ARCH}
Installed-Size: ${INSTALLED_KB}
Maintainer: schnorbert <schnorbert@users.noreply.github.com>
Homepage: https://github.com/schnorbert/Journeys-in-Middle-earth-Reader-Linux
Depends: python3 (>= 3.10), python3-pil, python3-gi, gir1.2-gtk-4.0 | gir1.2-gtk-3.0, gir1.2-gstreamer-1.0, gstreamer1.0-plugins-base, gstreamer1.0-pipewire | scrot, tesseract-ocr, tesseract-ocr-eng, pipewire-bin | pulseaudio-utils | alsa-utils | ffmpeg
Recommends: scrot
Description: Offline OCR + Piper TTS narrator for Journeys in Middle-earth
 Automatically detects and reads black story dialog boxes from
 The Lord of the Rings: Journeys in Middle-earth using Tesseract OCR
 and bundled offline Piper neural text-to-speech.
EOF

echo "==> 4/4 Building ${OUT_DEB}"
dpkg-deb --root-owner-group --build "$STAGE_DIR" "$OUT_DEB"
ls -lh "$OUT_DEB"
