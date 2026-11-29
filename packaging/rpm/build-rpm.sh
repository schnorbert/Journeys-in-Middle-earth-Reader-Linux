#!/usr/bin/env bash
set -euo pipefail

# Build a Fedora/openSUSE .rpm package bundling jime_reader + offline Piper TTS + voice model,
# declaring native Fedora dependencies (tesseract, python3-pillow, python3-gobject, gtk4,
# gstreamer1-plugins-base, pipewire-gstreamer, pipewire-utils).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

VERSION="${VERSION:-$(python3 -c 'import re, pathlib; m = re.search(r"__version__\s*=\s*\"([^\"]+)\"", pathlib.Path("'"${REPO_ROOT}/jime_reader/__init__.py"'").read_text()); print(m.group(1))')}"
ARCH="${ARCH:-$(uname -m)}"
case "$ARCH" in
  x86_64)  RPM_ARCH="x86_64";  PIPER_ARCH="x86_64" ;;
  aarch64) RPM_ARCH="aarch64"; PIPER_ARCH="aarch64" ;;
  *)
    echo "Unsupported architecture for .rpm build: $ARCH" >&2
    exit 1
    ;;
esac

PIPER_VERSION="${PIPER_VERSION:-2023.11.14-2}"
VOICE_NAME="${VOICE_NAME:-en_GB-alan-medium}"
VOICE_URL_PATH="${VOICE_URL_PATH:-en/en_GB/alan/medium}"

CACHE_DIR="${REPO_ROOT}/build/appimage/cache"
RPMTOP="${REPO_ROOT}/build/rpm"
STAGE_ROOT="${RPMTOP}/stage"
DIST_DIR="${REPO_ROOT}/dist"

rm -rf "$RPMTOP"
mkdir -p \
  "${RPMTOP}"/{BUILD,RPMS,SOURCES,SPECS,SRPMS} \
  "${STAGE_ROOT}/usr/bin" \
  "${STAGE_ROOT}/usr/lib/jime-reader/models" \
  "${STAGE_ROOT}/usr/share/applications" \
  "${STAGE_ROOT}/usr/share/icons/hicolor/scalable/apps" \
  "${STAGE_ROOT}/usr/share/doc/jime-reader" \
  "$CACHE_DIR" \
  "$DIST_DIR"

echo "==> 1/4 Copying Python package, launcher, icon, desktop entry, and licenses"
cp -r "${REPO_ROOT}/jime_reader" "${STAGE_ROOT}/usr/lib/jime-reader/"
find "${STAGE_ROOT}/usr/lib/jime-reader" -name "__pycache__" -type d -exec rm -rf {} +

cat > "${STAGE_ROOT}/usr/bin/jime-reader" <<EOF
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
chmod 0755 "${STAGE_ROOT}/usr/bin/jime-reader"

cp "${REPO_ROOT}/packaging/appimage/jime-reader.desktop" "${STAGE_ROOT}/usr/share/applications/jime-reader.desktop"
cp "${REPO_ROOT}/packaging/appimage/jime-reader.svg" "${STAGE_ROOT}/usr/share/icons/hicolor/scalable/apps/jime-reader.svg"
cp "${REPO_ROOT}/LICENSE" "${STAGE_ROOT}/usr/share/doc/jime-reader/LICENSE"
cp "${REPO_ROOT}/THIRD_PARTY_LICENSES.md" "${STAGE_ROOT}/usr/share/doc/jime-reader/THIRD_PARTY_LICENSES.md"

echo "==> 2/4 Bundling standalone Piper TTS (${PIPER_VERSION}, ${PIPER_ARCH})"
PIPER_TAR="${CACHE_DIR}/piper_linux_${PIPER_ARCH}_${PIPER_VERSION}.tar.gz"
if [[ ! -f "$PIPER_TAR" ]]; then
  curl -fL \
    "https://github.com/rhasspy/piper/releases/download/${PIPER_VERSION}/piper_linux_${PIPER_ARCH}.tar.gz" \
    -o "$PIPER_TAR"
fi
tar -xzf "$PIPER_TAR" -C "${STAGE_ROOT}/usr/lib/jime-reader"
chmod 0755 "${STAGE_ROOT}/usr/lib/jime-reader/piper/piper"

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
cp "$VOICE_ONNX" "${STAGE_ROOT}/usr/lib/jime-reader/models/${VOICE_NAME}.onnx"
cp "$VOICE_JSON" "${STAGE_ROOT}/usr/lib/jime-reader/models/${VOICE_NAME}.onnx.json"

SPEC_FILE="${RPMTOP}/SPECS/jime-reader.spec"
cat > "$SPEC_FILE" <<EOF
%global debug_package %{nil}
%define __strip /bin/true
%define _binary_payload w2.xzdio

Name:           jime-reader
Version:        ${VERSION}
Release:        1
Summary:        Offline OCR + Piper TTS narrator for Journeys in Middle-earth
License:        MIT
URL:            https://github.com/schnorbert/Journeys-in-Middle-earth-Reader-Linux
BuildArch:      ${RPM_ARCH}
AutoReqProv:    no

Requires:       python3
Requires:       python3-pillow
Requires:       python3-gobject
Requires:       gtk4
Requires:       gstreamer1-plugins-base
Requires:       pipewire-gstreamer
Requires:       pipewire-utils
Requires:       tesseract

%description
Automatically detects and reads black story dialog boxes from
The Lord of the Rings: Journeys in Middle-earth using Tesseract OCR
and bundled offline Piper neural text-to-speech.

%install
mkdir -p %{buildroot}
cp -a ${STAGE_ROOT}/* %{buildroot}/

%files
%defattr(-,root,root,-)
/usr/bin/jime-reader
/usr/lib/jime-reader
/usr/share/applications/jime-reader.desktop
/usr/share/icons/hicolor/scalable/apps/jime-reader.svg
/usr/share/doc/jime-reader
EOF

echo "==> 4/4 Building RPM package"
rpmbuild --define "_topdir ${RPMTOP}" --target "${RPM_ARCH}" -bb "$SPEC_FILE"

BUILT_RPM="$(find "${RPMTOP}/RPMS" -name '*.rpm' | head -n 1)"
OUT_RPM="${DIST_DIR}/jime-reader-${VERSION}-1.${RPM_ARCH}.rpm"
cp "$BUILT_RPM" "$OUT_RPM"
ls -lh "$OUT_RPM"
