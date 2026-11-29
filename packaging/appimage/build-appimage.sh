#!/usr/bin/env bash
set -euo pipefail

# Build a self-contained portable AppImage bundling:
#   - jime_reader (desktop window + CLI)
#   - Tesseract OCR + eng.traineddata + isolated shared libraries
#   - Piper offline neural TTS binary + runtime libs
#   - en_GB-alan-medium offline British narrator voice model
#
# Run on Ubuntu 22.04 (recommended for widest glibc compatibility) or any Linux
# host with `tesseract`, `curl`, and `tar` installed.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

ARCH="${ARCH:-$(uname -m)}"
case "$ARCH" in
  x86_64)  PIPER_ARCH="x86_64";  APPIMAGETOOL_ARCH="x86_64" ;;
  aarch64) PIPER_ARCH="aarch64"; APPIMAGETOOL_ARCH="aarch64" ;;
  *)
    echo "Unsupported architecture for AppImage build: $ARCH" >&2
    exit 1
    ;;
esac

PIPER_VERSION="${PIPER_VERSION:-2023.11.14-2}"
VOICE_NAME="${VOICE_NAME:-en_GB-alan-medium}"
VOICE_URL_PATH="${VOICE_URL_PATH:-en/en_GB/alan/medium}"
TESS_LANGS="${TESS_LANGS:-eng}"

BUILD_DIR="${REPO_ROOT}/build/appimage"
APPDIR="${BUILD_DIR}/AppDir"
CACHE_DIR="${BUILD_DIR}/cache"
DIST_DIR="${REPO_ROOT}/dist"
OUTPUT_APPIMAGE="${DIST_DIR}/Journeys-in-Middle-earth-Reader-${ARCH}.AppImage"

rm -rf "$APPDIR"
mkdir -p \
  "${APPDIR}/usr/bin" \
  "${APPDIR}/usr/share/jime-reader" \
  "${APPDIR}/opt/tesseract/bin" \
  "${APPDIR}/opt/tesseract/lib" \
  "${APPDIR}/opt/tesseract/share/tessdata" \
  "${APPDIR}/opt/models" \
  "$CACHE_DIR" \
  "$DIST_DIR"

echo "==> 1/6 Copying jime_reader Python package, licenses, and desktop metadata"
cp -r "${REPO_ROOT}/jime_reader" "${APPDIR}/usr/share/jime-reader/"
find "${APPDIR}/usr/share/jime-reader" -name "__pycache__" -type d -exec rm -rf {} +

mkdir -p "${APPDIR}/usr/share/doc/jime-reader"
cp "${REPO_ROOT}/LICENSE" "${APPDIR}/usr/share/doc/jime-reader/LICENSE"
cp "${REPO_ROOT}/THIRD_PARTY_LICENSES.md" "${APPDIR}/usr/share/doc/jime-reader/THIRD_PARTY_LICENSES.md"

cp "${SCRIPT_DIR}/AppRun" "${APPDIR}/AppRun"
cp "${SCRIPT_DIR}/jime-reader.desktop" "${APPDIR}/jime-reader.desktop"
cp "${SCRIPT_DIR}/jime-reader.svg" "${APPDIR}/jime-reader.svg"
ln -sf jime-reader.svg "${APPDIR}/.DirIcon"
chmod +x "${APPDIR}/AppRun"

echo "==> 2/6 Bundling Tesseract OCR and isolated shared libraries"
TESS_BIN="$(command -v tesseract || true)"
if [[ -z "$TESS_BIN" ]]; then
  echo "Error: tesseract must be installed on the build machine." >&2
  exit 1
fi
cp -L "$TESS_BIN" "${APPDIR}/opt/tesseract/bin/tesseract"
chmod +x "${APPDIR}/opt/tesseract/bin/tesseract"

# Copy non-core shared libraries required by tesseract into opt/tesseract/lib/
is_excluded_lib() {
  local name="$1"
  case "$name" in
    ld-linux*.so*|libc.so.*|libm.so.*|libdl.so.*|librt.so.*|libpthread.so.*|\
    libresolv.so.*|libnss_*.so*|libnsl.so.*|libutil.so.*|libgcc_s.so.*|\
    libstdc++.so.*|libz.so.*|libmvec.so.*)
      return 0 ;;
    *)
      return 1 ;;
  esac
}

copy_deps_recursive() {
  local binary="$1"
  while IFS= read -r libpath; do
    [[ -n "$libpath" && -f "$libpath" ]] || continue
    local base
    base="$(basename "$libpath")"
    if is_excluded_lib "$base"; then
      continue
    fi
    if [[ ! -f "${APPDIR}/opt/tesseract/lib/${base}" ]]; then
      cp -L "$libpath" "${APPDIR}/opt/tesseract/lib/${base}"
      copy_deps_recursive "$libpath"
    fi
  done < <(ldd "$binary" 2>/dev/null | awk '/=> \// {print $3}')
}
copy_deps_recursive "$TESS_BIN"

# Locate tessdata directory on Debian/Ubuntu, Fedora, or Arch
TESSDATA_SRC=""
for candidate in \
  /usr/share/tesseract-ocr/5/tessdata \
  /usr/share/tesseract-ocr/4.00/tessdata \
  /usr/share/tesseract/tessdata \
  /usr/share/tessdata; do
  if [[ -d "$candidate" ]]; then
    TESSDATA_SRC="$candidate"
    break
  fi
done

if [[ -z "$TESSDATA_SRC" ]]; then
  echo "Error: could not locate system tessdata directory." >&2
  exit 1
fi

for lang in $TESS_LANGS; do
  if [[ ! -f "${TESSDATA_SRC}/${lang}.traineddata" ]]; then
    echo "Error: missing ${TESSDATA_SRC}/${lang}.traineddata" >&2
    exit 1
  fi
  cp -L "${TESSDATA_SRC}/${lang}.traineddata" "${APPDIR}/opt/tesseract/share/tessdata/"
done

cat > "${APPDIR}/usr/bin/tesseract" <<'EOF'
#!/usr/bin/env bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export LD_LIBRARY_PATH="${HERE}/opt/tesseract/lib${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
export TESSDATA_PREFIX="${HERE}/opt/tesseract/share/tessdata"
exec "${HERE}/opt/tesseract/bin/tesseract" "$@"
EOF
chmod +x "${APPDIR}/usr/bin/tesseract"

echo "==> 3/6 Downloading & bundling standalone Piper TTS (${PIPER_VERSION}, ${PIPER_ARCH})"
PIPER_TAR="${CACHE_DIR}/piper_linux_${PIPER_ARCH}_${PIPER_VERSION}.tar.gz"
if [[ ! -f "$PIPER_TAR" ]]; then
  curl -fL \
    "https://github.com/rhasspy/piper/releases/download/${PIPER_VERSION}/piper_linux_${PIPER_ARCH}.tar.gz" \
    -o "$PIPER_TAR"
fi
tar -xzf "$PIPER_TAR" -C "${APPDIR}/opt"
chmod +x "${APPDIR}/opt/piper/piper"

cat > "${APPDIR}/usr/bin/piper" <<'EOF'
#!/usr/bin/env bash
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
exec "${HERE}/opt/piper/piper" "$@"
EOF
chmod +x "${APPDIR}/usr/bin/piper"

echo "==> 4/6 Downloading & bundling offline voice model (${VOICE_NAME})"
VOICE_ONNX="${CACHE_DIR}/${VOICE_NAME}.onnx"
VOICE_JSON="${CACHE_DIR}/${VOICE_NAME}.onnx.json"
VOICE_BASE_URL="https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/${VOICE_URL_PATH}"
if [[ ! -f "$VOICE_ONNX" ]]; then
  curl -fL "${VOICE_BASE_URL}/${VOICE_NAME}.onnx" -o "$VOICE_ONNX"
fi
if [[ ! -f "$VOICE_JSON" ]]; then
  curl -fL "${VOICE_BASE_URL}/${VOICE_NAME}.onnx.json" -o "$VOICE_JSON"
fi
cp "$VOICE_ONNX" "${APPDIR}/opt/models/${VOICE_NAME}.onnx"
cp "$VOICE_JSON" "${APPDIR}/opt/models/${VOICE_NAME}.onnx.json"

# Ensure AppRun points at the selected voice if VOICE_NAME was overridden
sed -i "s|en_GB-alan-medium.onnx|${VOICE_NAME}.onnx|g" "${APPDIR}/AppRun"

echo "==> 5/6 Downloading appimagetool (${APPIMAGETOOL_ARCH})"
APPIMAGETOOL="${CACHE_DIR}/appimagetool-${APPIMAGETOOL_ARCH}.AppImage"
if [[ ! -f "$APPIMAGETOOL" ]]; then
  curl -fL \
    "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-${APPIMAGETOOL_ARCH}.AppImage" \
    -o "$APPIMAGETOOL"
  chmod +x "$APPIMAGETOOL"
fi

echo "==> 6/6 Building ${OUTPUT_APPIMAGE}"
ARCH="$APPIMAGETOOL_ARCH" "$APPIMAGETOOL" --appimage-extract-and-run "$APPDIR" "$OUTPUT_APPIMAGE"
chmod +x "$OUTPUT_APPIMAGE"

echo ""
echo "Built AppImage successfully:"
ls -lh "$OUTPUT_APPIMAGE"
