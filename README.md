<p align="center">
  <img src="assets/icon.png" width="96" alt="Utter">
</p>
<h1 align="center">Utter</h1>
<p align="center"><b>Select it. Hear it.</b><br>
A tiny Windows tray app that reads any text aloud with modern neural voices — 100% offline, on your CPU.</p>

<p align="center">
  <a href="https://github.com/SwitchmanPlay/utter/releases/latest"><b>⬇ Download the latest release</b></a>
  · <a href="#install">Install</a>
  · <a href="#models">Models</a>
  · <a href="#build-the-exe-yourself">Build the .exe</a>
  · <a href="CHANGELOG.md">Changelog</a>
</p>

---

## What it does

You are reading an AI answer, a long e-mail, a Wikipedia page. Select the text, press **`Ctrl+Alt+R`**,
and Utter speaks it — in English, German, Ukrainian, Russian or 27 other languages, switching
automatically mid-text. No account, no cloud, no GPU, no telemetry. Models are downloaded once into
`%APPDATA%\Utter\models` and everything after that happens on your machine.

The name: *to utter* = to say something aloud. That is the whole product.

## Features

- **Read selection anywhere** — `Ctrl+Alt+R` copies the selected text from whatever app is in front, speaks it, and puts your clipboard back (text, images, files). Works on every keyboard layout.
- **Read clipboard** (`Ctrl+Alt+C`), **pause/resume** (`Ctrl+Alt+Space`), **stop** (`Ctrl+Alt+X`), **show/hide** (`Ctrl+Alt+U`). All rebindable.
- **Text pad** — paste or type, hit **Speak** (`F5`), select a passage to speak only that, export to WAV (`Ctrl+S`).
- **Mini player** pops up next to the cursor while speaking: pause, stop, or **Open** — which hides the mini player and brings the text into the main window. Drag it by its text to move it; it then stays where you dropped it (also after a restart). Settings → General switches it back to following the cursor.
- **Speed 0.5× – 3×**, live, with a one-click reset.
- **Streaming playback** — sentence 1 plays while sentence 2 is synthesised; first audio typically < 1 s on a modern CPU.
- **Numbers are spoken properly** in EN/DE/RU/UK — years, dates, times, prices, percentages, ordinals, version strings — with Slavic gender/case agreement ("в 2024 году" → "в две тысячи двадцать четвёртом году", "2 книги" → "дві книги"). Toggle in Settings.
- **Brackets become pauses** — "(like this)" is read as a short aside instead of being garbled or swallowed.
- **Markdown-aware** — headings, bold, bullets, links and code fences are cleaned so AI answers sound like prose; URLs are read as "link" (configurable).
- **Language memory** — a chunk like "2024." or "OK." keeps the language of the surrounding paragraph instead of flipping to English.
- **Voice cloning** (Pocket TTS) — point at a 5–10 s WAV of a voice and Pocket TTS speaks English in that voice.
- **Tray app** — closes to tray, single instance, optional start-with-Windows (asked once on first run).

## Models

All models run through [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (ONNX Runtime, CPU only).
Download any of them from **Tools › Settings › Models**; switch with one click.

| Model | Languages | Size | Licence | Why you'd pick it |
|---|---|---|---|---|
| **Supertonic 3 (int8)** ⭐ default | 31 incl. EN/DE/UK/RU | ~150 MB | OpenRAIL-M | Best multilingual quality on CPU, auto language switching, 10 voices, very fast |
| Pocket TTS (int8) | EN | ~100 MB | CC-BY 4.0 | Kyutai's 100M model; most natural English + **voice cloning** from a WAV |
| Kitten TTS Nano v0.2 | EN | ~30 MB | Apache-2.0 | 15M params, absurdly small, instant; 8 voices |
| Kitten TTS Mini v0.1 | EN | ~80 MB | Apache-2.0 | Bigger Kitten, better prosody |
| Kokoro 82M v0.19 | EN | ~330 MB | Apache-2.0 | Classic, very natural English, 11 named voices |
| Kokoro 82M v1.1 (int8) | EN + ZH | ~130 MB | Apache-2.0 | 103 voices (unnamed — use Preview) |
| Piper Thorsten | DE | ~65 MB | MIT | Tiny, instant, a bit robotic |
| Piper Lessac | EN-US | ~65 MB | MIT | Tiny fallback |
| Piper Ukrainian / Lada | UK | ~65 / 20 MB | MIT | Tiny fallbacks |
| Piper Irina / Denis / Dmitri / Ruslan | RU | ~65 MB each | MIT | Four tiny Russian voices |

**Honest quality ranking (Sep 2026, CPU-only):** for English, Pocket TTS ≥ Kokoro ≥ Supertonic 3 > Kitten > Piper.
For German/Ukrainian/Russian, Supertonic 3 is the only modern option that runs on a CPU in real time; the
Piper voices are fallbacks. Bigger open models (Qwen3-TTS, Chatterbox, Fish/OpenAudio, F5) need a GPU and
PyTorch and are not in Utter on purpose.

## Install

**Release build (recommended)** — from [Releases](https://github.com/SwitchmanPlay/utter/releases):

- `Utter-x.y.z-Setup.exe` — installer (per-user, no admin rights needed), adds Start-menu entry, uninstaller.
- `Utter-x.y.z-portable.zip` — unzip anywhere, run `Utter.exe`.

First launch opens the model manager: download **Supertonic 3** (~150 MB) and press `Ctrl+Alt+R` on any text.
Utter then asks once whether it should start with Windows.

Windows SmartScreen may warn because the binary is not code-signed — click *More info › Run anyway*.

**From source** (Windows, Python 3.11/3.12):

```powershell
git clone https://github.com/SwitchmanPlay/utter
cd utter
py -3.12 -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

## Default hotkeys

| Action | Global | In the window |
|---|---|---|
| Read selected text | `Ctrl+Alt+R` | |
| Read clipboard | `Ctrl+Alt+C` | |
| Speak text pad | | `F5` |
| Pause / resume | `Ctrl+Alt+Space` | |
| Stop | `Ctrl+Alt+X` | `Esc` |
| Show / hide window | `Ctrl+Alt+U` | |
| Save as WAV | | `Ctrl+S` |
| Open text file | | `Ctrl+O` |
| Settings | | `Ctrl+,` |

Change them under **Tools › Settings › Hotkeys**.

- Global hotkeys are bound to the **key, not the letter**: `Ctrl+Alt+R` is the same key when a Russian or
  Ukrainian layout is active. Other characters (`Ctrl+/`, `Ctrl+Alt+Ö`) are looked up in your installed layouts.
- They match exactly. `Ctrl+Alt+Shift+R` does not trigger `Ctrl+Alt+R`, and the app in front no longer sees the key press.
- Windows gives a hotkey to one app only. If another app already has it, or you assigned a key twice, Utter names
  the action in a tray notification and in the status line. The other hotkeys keep working.
- New hotkeys on typing and navigation keys (letters, digits, Space, Esc, arrows, ...) need `Ctrl`, `Alt` or `Win`,
  because no other app gets the key any more. `Ins`, `F1`–`F24`, `Pause`, `ScrollLock` and `PrintScreen` work alone.
- AltGr counts as `Ctrl+Alt` on Windows. If right Alt + the key types a character on the active layout (AltGr+U is
  "ґ" on a Ukrainian one), Utter types that character instead of running the hotkey. Left `Ctrl+Alt` still works.

## Build the .exe yourself

The `.exe` is a [PyInstaller](https://pyinstaller.org) bundle: a folder `dist\Utter\` with `Utter.exe`
(windowed — **no console**), Python, Qt and sherpa-onnx inside. Models are *not* bundled; they are downloaded
by the app on first use.

```powershell
# one-time
py -3.12 -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements-dev.txt
winget install JRSoftware.InnoSetup      # only needed for -Installer

# build
.\scripts\build_windows.ps1              # -> dist\Utter\Utter.exe  +  dist\Utter-3.1.0-portable.zip
.\scripts\build_windows.ps1 -Installer   # -> also dist\Utter-3.1.0-Setup.exe
```

The script runs the unit tests first (skip with `-SkipTests`), then `pyinstaller packaging\utter.spec`, checks that
every `utter` module is in git and in the exe (`scripts\check_package.py`), zips the folder, and — with
`-Installer` — runs Inno Setup on `packaging\installer.iss`. It stops at the first step that fails.
If PowerShell refuses to run scripts: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

What the `.exe` does that `python run.py` does not: no console window (`console=False` in the spec),
embedded icon, and a stable install path for the start-with-Windows registry entry.

## Publish a release

Releases are built locally and uploaded with the [GitHub CLI](https://cli.github.com). GitHub Actions only runs the
lint and the tests.

```powershell
# bump the version in pyproject.toml, src/utter/__init__.py and packaging/installer.iss
# (a test checks that they agree), update CHANGELOG.md, then:
git add -A
git commit -m "v3.1.0"
.\scripts\build_windows.ps1 -Installer   # runs the tests and the package check; go on only if it succeeds
git tag v3.1.0
git push
git push --tags
gh release create v3.1.0 dist\Utter-3.1.0-Setup.exe dist\Utter-3.1.0-portable.zip --notes-file CHANGELOG.md
```

## How "read selection" works

There is no reliable cross-app API for "give me the selected text" on Windows, so Utter goes
through the clipboard:

1. Save the clipboard: text, HTML, RTF, images, copied files and the app's own formats.
2. Release the modifiers you are holding, send `Ctrl+C` to the app in front and press them again.
3. Wait up to 0.8 s for the clipboard to change, then read the text aloud.
4. Put the saved clipboard back about 250 ms later, unless you copied something else in the meantime.

If nothing was selected, the clipboard is not touched and Utter reads the text that is already in it. If the
selection has no text (an image, for example), it tells you so. A few formats that only make sense inside the app that
copied them (private formats, OLE links) can't be saved. If a picture is offered in many encodings, only the bitmap and
usually the PNG are kept, and extra formats that take the other app longer than about 0.3 s are left out.

Apps that block `Ctrl+C` (some terminals, some Electron apps with custom bindings) and apps running as
administrator will not work with the selection hotkey — copy manually and use `Ctrl+Alt+C`.

## Architecture

```
src/utter/
  app.py               wiring: settings + speaker + hotkeys + windows + tray, single instance, autostart prompt
  settings.py          JSON settings in %APPDATA%\Utter\settings.json (UTTER_HOME overrides)
  hotkeys.py           hotkey strings -> key codes, conflicts, AltGr rule (pynput fallback outside Windows)
  winkeys.py           Windows: RegisterHotKey thread, keyboard layouts, SendInput (Ctrl+C)
  selection.py         the read-selection flow: save clipboard, copy, read, restore
  clipboard.py         Windows clipboard: save and restore every format
  tts/text.py          markdown stripping, bracket handling, sentence chunking, language detection with memory
  tts/numbers.py       number verbalisation for en/de/ru/uk (years, dates, money, %, ordinals, agreement)
  tts/engine.py        sherpa-onnx OfflineTts wrapper (Supertonic / Kokoro / Piper / Pocket / Kitten)
  tts/speaker.py       producer/consumer streaming playback via sounddevice, pause/stop, per-chunk language
  models/registry.py   model catalogue + on-disk detection
  models/download.py   downloader with safe tar extraction
  ui/                  PySide6: main window, settings dialog (model manager), mini player, tray, theme
packaging/             PyInstaller spec, Inno Setup script
scripts/               build_windows.ps1, check_package.py, make_icon.py
.github/workflows/     CI: lint, unit tests, import of every module
```

## Tests

```powershell
pip install numpy pytest
python -m pytest -q tests
```

The tests need no models or audio device. Most of them are pure Python (text cleaning, number verbalisation in four
languages, chunking, language detection, settings, model registry, hotkeys, the read-selection flow). On Windows
they also check hotkeys against the real keyboard layouts and the clipboard on a private window station, so your
own clipboard stays as it is. The settings-dialog tests run if PySide6 is installed.

## Known gaps (v3.1.0)

- Pocket TTS and Kitten TTS entries follow the sherpa-onnx ≥ 1.12.20 Python API and the `tts-models` release
  archive names as documented, but were added without a Windows box in the loop. If one fails to load,
  the error shows in the status bar and in `%APPDATA%\Utter\utter.log` — please open an issue with that line.
- Number verbalisation is rule-based. It handles the common shapes well; exotic ones ("5 100" with a plain
  space, model numbers like "RTX4060") are read literally. Turn it off in Settings if it gets in your way.
- Language auto-detection is a script + stop-word heuristic tuned for EN/DE/UK/RU. Fix the language in the
  combo box for anything exotic.
- Bringing the main window to the front from the mini player uses the Win32 foreground workarounds (Alt tap,
  then AttachThreadInput). Should work everywhere now; if Windows still only flashes the taskbar button, open an issue.
- Windows only for now. macOS/Linux mostly work in principle (Qt + sherpa-onnx are cross-platform) but
  autostart and the installer are Windows-specific, and hotkeys there go through pynput, which still depends on
  the active keyboard layout.
- If an app needs longer than 0.8 s to answer `Ctrl+C`, Utter has already given up, and the late copy stays in
  the clipboard.

## Credits

- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) — the runtime that makes all of this a `pip install`.
- Voices: [Supertonic 3](https://github.com/supertone-inc/supertonic) (Supertone), [Pocket TTS](https://github.com/kyutai-labs/pocket-tts) (Kyutai),
  [Kitten TTS](https://github.com/KittenML/KittenTTS), [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) (hexgrad), [Piper](https://github.com/rhasspy/piper).

## Licence

MIT — see [LICENSE](LICENSE). Model weights keep their own licences (see table above).
