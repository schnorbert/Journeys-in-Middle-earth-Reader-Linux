# Third-Party Licenses & Attributions

The `jime_reader` source code in this repository is licensed under the **MIT License** (see [LICENSE](LICENSE)).

The prebuilt portable **AppImage** release bundles the following open-source / Creative Commons third-party components, each governed by its respective license:

---

## 1. Piper TTS (`rhasspy/piper`) & `piper-phonemize`
- **Project:** https://github.com/rhasspy/piper
- **License:** MIT License
- **Note:** `jime_reader` invokes `piper` solely as a separate command-line subprocess. The prebuilt Piper binary package also includes ONNX Runtime (MIT) and `espeak-ng` (GPLv3, see below).

## 2. ONNX Runtime (`microsoft/onnxruntime`)
- **Project:** https://github.com/microsoft/onnxruntime
- **License:** MIT License

## 3. eSpeak NG (`espeak-ng/espeak-ng`)
- **Project & Source Code:** https://github.com/espeak-ng/espeak-ng
- **Piper Phonemizer Source:** https://github.com/rhasspy/piper-phonemize
- **License:** GNU General Public License v3.0 or later (**GPL-3.0-or-later**)
- **License Text:** https://www.gnu.org/licenses/gpl-3.0.txt
- **Note:** Bundled inside the prebuilt `piper` runtime for grapheme-to-phoneme conversion. Complete corresponding source code is available at the upstream repositories linked above.

## 4. `en_GB-alan-medium` Voice Model
- **Model Repository:** https://huggingface.co/rhasspy/piper-voices/tree/v1.0.0/en/en_GB/alan/medium
- **Upstream Voice Dataset:** Alan Pope (`en_UK/apope_low`), Mycroft AI `mimic3-voices` — https://github.com/MycroftAI/mimic3-voices/tree/master/voices/en_UK/apope_low
- **License:**
  - Upstream dataset: **Creative Commons Attribution-ShareAlike 4.0 International (CC-BY-SA-4.0)** — https://creativecommons.org/licenses/by-sa/4.0/
  - Piper voices repository: MIT License
- **Attribution:** Voice recordings by Alan Pope / Mycroft AI; Piper model trained and distributed by Rhasspy (`rhasspy/piper-voices`). No modifications were made to the distributed model weights.

## 5. Tesseract OCR & `eng.traineddata`
- **Project:** https://github.com/tesseract-ocr/tesseract
- **Trained Data:** https://github.com/tesseract-ocr/tessdata
- **License:** Apache License 2.0 — https://www.apache.org/licenses/LICENSE-2.0

## 6. Leptonica & Image Codec Libraries (bundled with Tesseract)
- **Leptonica:** https://github.com/DanBloomberg/leptonica — **BSD-2-Clause License**
- Standard open-source image/archive codec shared libraries (`libpng`, `libjpeg-turbo`, `libtiff`, `libwebp`, `libopenjp2`, `libgif`, `libarchive`, etc.) from Ubuntu 22.04 (`main`/`universe`), distributed under their respective permissive open-source licenses (BSD, MIT, Zlib, IJG).

## 7. AppImage Runtime (`AppImage/appimagetool`)
- **Project:** https://github.com/AppImage/appimagetool
- **License:** MIT License

---

*Note: This tool is an independent, unofficial accessibility/narration utility and is not affiliated with or endorsed by Fantasy Flight Games or Middle-earth Enterprises. No copyrighted game assets or story text are included in this repository or its releases.*
