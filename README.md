# The Lord of the Rings: Journeys in Middle-earth Companion App Narrator (Linux)

Reads story text from *The Lord of the Rings: Journeys in Middle-earth* out loud on Linux using **Tesseract OCR** and **offline Piper neural TTS**—with native **Wayland (GNOME/KDE PipeWire)**, **wlroots (`grim`)**, and **X11** support.

Unlike the Windows AutoHotkey version (which switches to Microsoft Edge to trigger Read Aloud), this Linux narrator speaks directly in the background with **zero focus stealing**, **no browser window**, and **100% offline neural voices**.

---

## Easiest Way to Use (Portable AppImage — No Installing Needed)

The AppImage packs the app, **Tesseract OCR**, **Piper TTS**, and the **offline British narrator voice** into a single portable file:

1. Download **`Journeys-in-Middle-earth-Reader-x86_64.AppImage`** from the **Releases** page.
2. Right-click the file → **Properties** → enable **Executable as Program** (or run `chmod +x Journeys-in-Middle-earth-Reader-x86_64.AppImage`).
3. **Double-click** the file to open the narrator window:
   - Click **Test Voice** to hear the offline narrator immediately.
   - Click **Start Narrating** and pick the *Journeys in Middle-earth* window.
   - *(Optional, one-time)* Click **Enable Right-Click** inside the window and log out/in once so right-clicking in-game narrates automatically just like on Windows (or use the **Read Now** button / a desktop shortcut).

> **Tip:** You can also pass any CLI flag to the AppImage, e.g. `./Journeys-in-Middle-earth-Reader-x86_64.AppImage --trigger-now` for a GNOME/KDE keyboard shortcut.

---

## Publishing a Release AppImage on GitHub

This repository includes a GitHub Actions workflow ([release-appimage.yml](.github/workflows/release-appimage.yml)) that automatically builds, smoke-tests, and attaches the portable AppImage to a GitHub Release whenever you push a version tag:

```bash
git tag v0.1.0
git push origin v0.1.0
```

You can also trigger a build manually from the **Actions → Build & Release AppImage → Run workflow** button in GitHub.

### Building the AppImage locally

```bash
./packaging/appimage/build-appimage.sh
```
The finished file is written to `dist/Journeys-in-Middle-earth-Reader-<arch>.AppImage`.

---

## Running from Source (Developers / Custom Setup)

### 1. Install dependencies, Piper, and a narrator voice

```bash
./install.sh
```

Test the voice immediately:
```bash
./jime-reader --test-tts "The shadow lengthens across Eriador."
```

### 2. Launch the desktop window or CLI

```bash
# Open the desktop window
./jime-reader --gui

# Or run in the terminal (right-click to narrate, F9 to quit)
./jime-reader
```

### 3. Global right-click vs. Desktop Keyboard Shortcut

- **Global right-click (exact Windows behavior):** add yourself to the `input` group once and log out/in:
  ```bash
  sudo usermod -aG input $USER
  ```
- **Without `input` group:** start the narrator (`--gui` or `--trigger signal`) and bind a GNOME/KDE keyboard shortcut to:
  ```bash
  /path/to/jime-reader --trigger-now
  ```

---

## Configuration & Tuning

Copy `config.toml.example` to `config.toml` (or `~/.config/jime-reader/config.toml`) to customize:
- **Crop region** (`x`, `y`, `width`, `height` — defaults to the Windows `70% × 52%` middle band)
- **Trigger button & delay** (`right_click`, `middle_click`, `side_back`, `delay_seconds`)
- **OCR language** (`eng`, `deu`, `fra`, `spa`, etc.)
- **Speaking speed & pause** (`length_scale`, `sentence_silence`)

Inspect the exact cropped image sent to OCR:
```bash
./jime-reader --debug-save /tmp/jime-crop.png -v
```

---

## License

MIT — based on [Journeys-in-Middle-earth-Reader](https://github.com/schnorbert/Journeys-in-Middle-earth-Reader) and [KnightDevRedEmber/GameVoiceReader](https://github.com/KnightDevRedEmber/GameVoiceReader).
