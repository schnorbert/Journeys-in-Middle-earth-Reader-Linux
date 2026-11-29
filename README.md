# The Lord of the Rings: Journeys in Middle-earth Companion App Narrator (Linux)

Automatically detects and reads story dialog boxes from *The Lord of the Rings: Journeys in Middle-earth* out loud on Linux using **Tesseract OCR** and **offline Piper neural TTS**—with native **Wayland (GNOME/KDE PipeWire)**, **wlroots (`grim`)**, and **X11** support.

### Why this is cleaner than the Windows version
- **Automatic black dialog box detection (any size):** Detects the game's pure-black story boxes dynamically and crops strictly inside their borders—ignoring map tiles, the `Continue` button, and HUD bars.
- **Auto-Watch narration (zero setup):** Watches the game window and reads each new story dialog aloud automatically as soon as it appears—**no right-click permissions, no hotkeys, no browser window, no focus stealing**.
- **100% offline neural voice:** Ships with Piper TTS and a British English narrator voice (`en_GB-alan-medium`).

---

## Easiest Way to Use (Portable AppImage — No Installing Needed)

The AppImage packs the app, **Tesseract OCR**, **Piper TTS**, and the **offline British narrator voice** into a single portable file:

1. Download **`Journeys-in-Middle-earth-Reader-x86_64.AppImage`** from the **Releases** page.
2. Right-click the file → **Properties** → enable **Executable as Program** (or run `chmod +x Journeys-in-Middle-earth-Reader-x86_64.AppImage`).
3. **Double-click** the file to open the narrator window:
   - Click **Test Voice** to hear the offline narrator immediately.
   - Click **Start Narrating** and pick the *Journeys in Middle-earth* window.
   - Just play! Whenever a black story dialog box appears or changes, it reads it out loud automatically.
   - Use **Read Now** to replay the current box anytime, or **Stop Voice** to silence it.

> **Tip:** You can also pass any CLI flag to the AppImage, e.g. `./Journeys-in-Middle-earth-Reader-x86_64.AppImage --trigger-now` for a GNOME/KDE keyboard shortcut, or `--trigger evdev` for the classic Windows-style right-click mode.

---

## Publishing a Release AppImage on GitHub

This repository includes a GitHub Actions workflow ([release-appimage.yml](.github/workflows/release-appimage.yml)) that automatically builds, smoke-tests, and attaches the portable AppImage to a GitHub Release whenever you push a version tag:

```bash
git tag v0.2.0
git push origin v0.2.0
```

You can also trigger a build manually from the **Actions → Build & Release AppImage → Run workflow** button in GitHub.

### Building the AppImage locally

```bash
./packaging/appimage/build-appimage.sh
```
The finished file is written to `dist/Journeys-in-Middle-earth-Reader-<arch>.AppImage`.

---

## Running from Source (Developers / Custom Setup)

```bash
./install.sh
./jime-reader --gui        # Desktop window (Auto-Watch enabled)
./jime-reader              # Terminal Auto-Watch mode
```

### Configuration & Tuning
Copy `config.toml.example` to `config.toml` (or `~/.config/jime-reader/config.toml`) to customize OCR language, watch polling interval, speaking speed, or fallback crop coordinates.

To inspect the exact cropped image sent to OCR:
```bash
./jime-reader --gui --debug-save /tmp/jime-crop.png
```

---

## License & Third-Party Notices

`jime_reader` is licensed under the **MIT License** ([LICENSE](LICENSE)), based on [Journeys-in-Middle-earth-Reader](https://github.com/schnorbert/Journeys-in-Middle-earth-Reader) and [KnightDevRedEmber/GameVoiceReader](https://github.com/KnightDevRedEmber/GameVoiceReader).

The portable AppImage bundles third-party open-source and Creative Commons components (Tesseract OCR, Leptonica, Piper, ONNX Runtime, eSpeak NG, and the `en_GB-alan-medium` voice model). See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for full licenses, attributions, and upstream source links.
