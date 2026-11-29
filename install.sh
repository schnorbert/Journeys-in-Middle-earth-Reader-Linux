#!/usr/bin/env bash
set -euo pipefail

# Installer for Journeys in Middle-earth Reader (Linux)
# - Installs Tesseract OCR + PipeWire/GStreamer bindings via your distro package manager
# - Downloads the standalone offline Piper TTS binary
# - Downloads a British English narrator voice model (en_GB-alan-medium by default)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PIPER_VERSION="${PIPER_VERSION:-2023.11.14-2}"
VOICE_NAME="${VOICE_NAME:-en_GB-alan-medium}"
VOICE_URL_PATH="${VOICE_URL_PATH:-en/en_GB/alan/medium}"
SKIP_SYS_PKGS="${SKIP_SYS_PKGS:-0}"

ARCH="$(uname -m)"
case "$ARCH" in
  x86_64)  PIPER_ARCH="x86_64" ;;
  aarch64) PIPER_ARCH="aarch64" ;;
  armv7l)  PIPER_ARCH="armv7l" ;;
  *)
    echo "Unsupported CPU architecture for prebuilt Piper binary: $ARCH" >&2
    exit 1
    ;;
esac

echo "==> Step 1/3: System packages (Tesseract OCR, Pillow, PyGObject, PipeWire GStreamer)"
if [[ "$SKIP_SYS_PKGS" == "1" ]]; then
  echo "    Skipping system package installation (SKIP_SYS_PKGS=1)."
elif command -v dnf >/dev/null 2>&1; then
  sudo dnf install -y \
    tesseract \
    python3-pillow \
    python3-gobject \
    gstreamer1-plugins-base \
    pipewire-gstreamer \
    pipewire-utils \
    curl tar
elif command -v apt-get >/dev/null 2>&1; then
  sudo apt-get update
  sudo apt-get install -y \
    tesseract-ocr \
    python3-pil \
    python3-gi \
    gir1.2-gstreamer-1.0 \
    gstreamer1.0-pipewire \
    gstreamer1.0-plugins-base \
    pipewire-bin \
    curl tar
elif command -v pacman >/dev/null 2>&1; then
  sudo pacman -S --needed \
    tesseract \
    tesseract-data-eng \
    python-pillow \
    python-gobject \
    gst-plugins-base \
    gst-plugin-pipewire \
    pipewire \
    curl tar
else
  echo "    Unknown package manager. Please install: tesseract, python3-pillow, python3-gobject, gstreamer pipewiresrc, pw-play."
fi

echo "==> Step 2/3: Downloading standalone Piper TTS (${PIPER_VERSION}, ${PIPER_ARCH})"
PIPER_DIR="${SCRIPT_DIR}/piper"
if [[ -x "${PIPER_DIR}/piper" ]]; then
  echo "    Piper already installed at ${PIPER_DIR}/piper"
else
  TMP_TAR="$(mktemp /tmp/piper-XXXXXX.tar.gz)"
  trap 'rm -f "$TMP_TAR"' EXIT
  PIPER_URL="https://github.com/rhasspy/piper/releases/download/${PIPER_VERSION}/piper_linux_${PIPER_ARCH}.tar.gz"
  curl -fL "$PIPER_URL" -o "$TMP_TAR"
  tar -xzf "$TMP_TAR" -C "$SCRIPT_DIR"
  chmod +x "${PIPER_DIR}/piper"
  echo "    Installed Piper to ${PIPER_DIR}/piper"
fi

echo "==> Step 3/3: Downloading offline Piper voice model (${VOICE_NAME})"
MODELS_DIR="${SCRIPT_DIR}/models"
mkdir -p "$MODELS_DIR"
BASE_URL="https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/${VOICE_URL_PATH}"

if [[ ! -f "${MODELS_DIR}/${VOICE_NAME}.onnx" ]]; then
  curl -fL "${BASE_URL}/${VOICE_NAME}.onnx" -o "${MODELS_DIR}/${VOICE_NAME}.onnx"
fi
if [[ ! -f "${MODELS_DIR}/${VOICE_NAME}.onnx.json" ]]; then
  curl -fL "${BASE_URL}/${VOICE_NAME}.onnx.json" -o "${MODELS_DIR}/${VOICE_NAME}.onnx.json"
fi

chmod +x "${SCRIPT_DIR}/jime-reader"

echo ""
echo "Setup complete!"
echo "Test TTS right now:"
echo "  ${SCRIPT_DIR}/jime-reader --test-tts \"The Road goes ever on and on, down from the door where it began.\""
echo ""
if ! id -nG "$USER" | tr ' ' '\n' | grep -qx input; then
  echo "Optional (for global right-click listening on Wayland, just like the Windows version):"
  echo "  sudo usermod -aG input \$USER"
  echo "Then log out and log back in."
  echo ""
  echo "Or bind a desktop keyboard shortcut to: ${SCRIPT_DIR}/jime-reader --trigger-now"
fi
