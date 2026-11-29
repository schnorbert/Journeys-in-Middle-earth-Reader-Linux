# The Lord of the Rings: Journeys in Middle-earth Companion App Narrator (Linux)

Automatically detects and reads story dialog boxes from *The Lord of the Rings: Journeys in Middle-earth* out loud on Linux using **Tesseract OCR** and **offline Piper neural TTS**—with native **Wayland (GNOME/KDE PipeWire)**, **wlroots (`grim`)**, and **X11** support.

### Features
- **Automatic dialog box detection (any size):** Detects the game's black story boxes dynamically and crops strictly inside their borders—ignoring map tiles, buttons, and HUD bars.
- **Auto-Watch narration:** Watches the game window and reads each new story dialog aloud automatically as soon as it appears—no hotkeys or extra permissions needed.
- **100% offline neural voice:** Bundles Piper TTS with a British English narrator voice (`en_GB-alan-medium`).

---

## Download & Install (Recommended)

Download the package for your distro from the **[Releases](https://github.com/schnorbert/Journeys-in-Middle-earth-Reader-Linux/releases)** page:

### Fedora / openSUSE (`.rpm`)
1. Download **`jime-reader-*-1.x86_64.rpm`**.
2. **Double-click** the file to open **Software** and click **Install** *(or run `sudo dnf install ./jime-reader-*.rpm`)*.
3. Open **Journeys in Middle-earth Reader** from your Applications menu!

### Ubuntu / Debian / Linux Mint / Pop!_OS (`.deb`)
1. Download **`jime-reader_*_amd64.deb`**.
2. **Double-click** the file to open **Software / App Center** and click **Install** *(or run `sudo apt install ./jime-reader_*_amd64.deb`)*.
3. Open **Journeys in Middle-earth Reader** from your Applications menu!

### Any Other Linux / SteamOS Desktop (`.AppImage`)
1. Download **`Journeys-in-Middle-earth-Reader-x86_64.AppImage`**.
2. Right-click the file → **Properties** → enable **Executable as Program** *(or run `chmod +x Journeys-in-Middle-earth-Reader-x86_64.AppImage`)*.
3. **Right-click** the file → **Run as a Program** *(GNOME Files blocks double-clicking AppImages unless you install [Gear Lever](https://flathub.org/apps/it.mijorus.gearlever) or run `./Journeys-in-Middle-earth-Reader-x86_64.AppImage` in a terminal)*.

---

## Using the App

1. Click **Test Voice** to hear the offline narrator immediately.
2. Click **Start Narrating** and pick the *Journeys in Middle-earth* window.
3. Just play! Whenever a black story dialog box appears or changes, it reads it out loud automatically.
4. Use **Read Now** to replay the current box anytime, or **Stop Voice** to silence it.

> **Tip:** You can also pass CLI flags to `jime-reader` or the AppImage, e.g. `jime-reader --trigger-now` for a GNOME/KDE keyboard shortcut, or `jime-reader --trigger evdev` for right-click trigger mode.

---

## Building Releases

Pushing a version tag automatically builds, smoke-tests, and attaches `.rpm`, `.deb`, and `.AppImage` packages to a GitHub Release via [release-appimage.yml](.github/workflows/release-appimage.yml):

```bash
git tag v1.1.0
git push origin v1.1.0
```

You can also build locally:
```bash
./packaging/appimage/build-appimage.sh
./packaging/deb/build-deb.sh
./packaging/rpm/build-rpm.sh
```

---

## Running from Source

```bash
./install.sh
./jime-reader --gui        # Desktop window (Auto-Watch enabled)
./jime-reader              # Terminal Auto-Watch mode
```

Copy `config.toml.example` to `config.toml` (or `~/.config/jime-reader/config.toml`) to customize OCR language, watch polling interval, speaking speed, or fallback crop coordinates.

---

## License & Third-Party Notices

`jime_reader` is licensed under the **MIT License** ([LICENSE](LICENSE)), based on [Journeys-in-Middle-earth-Reader](https://github.com/schnorbert/Journeys-in-Middle-earth-Reader) and [KnightDevRedEmber/GameVoiceReader](https://github.com/KnightDevRedEmber/GameVoiceReader).

The prebuilt packages bundle third-party open-source and Creative Commons components (Tesseract OCR, Leptonica, Piper, ONNX Runtime, eSpeak NG, and the `en_GB-alan-medium` voice model). See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for full licenses, attributions, and upstream source links.
