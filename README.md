# The Lord of the Rings: Journeys in Middle-earth Companion App Narrator (Linux)

Reads story text from *The Lord of the Rings: Journeys in Middle-earth* out loud on Linux using **Tesseract OCR** and **offline Piper neural TTS**—with native **Wayland (GNOME/KDE PipeWire)**, **wlroots (`grim`)**, and **X11** support.

Unlike the Windows AutoHotkey version (which switches to Microsoft Edge to trigger Read Aloud), this Linux narrator speaks directly in the background through PipeWire/PulseAudio/ALSA with **zero focus stealing**, **no browser window**, and **100% offline neural voices**.

---

## How it works

1. **Startup (Wayland / GNOME & KDE):** Opens the standard desktop ScreenCast picker once—select the *Journeys in Middle-earth* window (or monitor). GNOME can remember this permission across runs.
2. **Trigger:** Right-click in-game (pass-through via `/dev/input`, identical to Windows `~RButton`), press a desktop keyboard shortcut (`jime-reader --trigger-now`), or press `Enter` in the terminal.
3. **Capture & OCR:** Waits `1.5s` for the dialog popup, grabs the current frame, crops the middle dialog band (`x=15%, y=14%, w=70%, h=52%`), upscales 2× with contrast normalization, and runs Tesseract OCR.
4. **Narration:** Streams raw PCM audio directly from **Piper TTS** into `pw-play` / `paplay` / `aplay` / `ffplay`. Clicking a new dialog immediately cancels the previous narration.

---

## Quick Start

### 1. Install dependencies, Piper, and a narrator voice

```bash
chmod +x install.sh
./install.sh
```

This installs `tesseract` + Python/PipeWire bindings via `dnf`/`apt`/`pacman`, downloads the standalone **Piper** binary into `./piper/`, and downloads the offline British narrator voice `en_GB-alan-medium` into `./models/`.

Test the voice immediately:
```bash
./jime-reader --test-tts "The shadow lengthens across Eriador."
```

### 2. Enable global right-click listening (optional, matches Windows)

On Wayland, applications cannot globally sniff mouse clicks for security reasons. To allow passive right-click detection (clicks still pass straight through to the game, and `F9` exits):

```bash
sudo usermod -aG input $USER
```
Log out and log back in once.

### 3. Run the narrator

```bash
./jime-reader
```
*(Or `python3 -m jime_reader`.)*

---

## Alternative Trigger: GNOME / KDE Keyboard Shortcut (no `input` group needed)

If you prefer not to join the `input` group:

1. Start the narrator in shortcut mode:
   ```bash
   ./jime-reader --trigger signal
   ```
2. In **GNOME Settings → Keyboard → Custom Shortcuts**, add a shortcut (for example `Super+R`) with command:
   ```bash
   /path/to/Journeys-in-Middle-earth-Reader-Linux/jime-reader --trigger-now
   ```

Every time you press the shortcut, it captures instantaneously from the already-approved PipeWire stream.

---

## Configuration & Tuning

Copy `config.toml.example` to `config.toml` (or `~/.config/jime-reader/config.toml`) to customize:
- **Crop region** (`x`, `y`, `width`, `height`)
- **Trigger button & delay** (`right_click`, `middle_click`, `side_back`, `delay_seconds`)
- **OCR language** (`eng`, `deu`, `fra`, `spa`, etc. — install the matching `tesseract-langpack-*` package)
- **Speaking speed & pause** (`length_scale`, `sentence_silence`)

### Checking your crop box
Run with `--debug-save` to inspect the exact preprocessed image sent to Tesseract:
```bash
./jime-reader --debug-save /tmp/jime-crop.png -v
```

### Switching windows / monitors on Wayland
```bash
./jime-reader --reset-portal
```

### Trying other offline Piper voices
Browse voices at [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/v1.0.0/en) and pass them to `install.sh`, for example:
```bash
VOICE_NAME=en_GB-northern_english_male-medium \
VOICE_URL_PATH=en/en_GB/northern_english_male/medium \
SKIP_SYS_PKGS=1 ./install.sh
```
Then select it with `--model ./models/en_GB-northern_english_male-medium.onnx` or in `config.toml`.

---

## License

MIT — based on [Journeys-in-Middle-earth-Reader](https://github.com/schnorbert/Journeys-in-Middle-earth-Reader) and [KnightDevRedEmber/GameVoiceReader](https://github.com/KnightDevRedEmber/GameVoiceReader).
