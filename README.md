# VERA

VERA is a local life assistant. She keeps a memory and a calendar, listens on the microphone, and answers in a window on this machine.

Python 3.12 or newer. Clone the repo, then work from that folder.

## Install

```bash
python3 -m venv .venv
```

macOS and Linux:

```bash
source .venv/bin/activate
```

Windows (Command Prompt):

```bat
.venv\Scripts\activate
```

Then install the extra that matches the machine.

## macOS

Apple silicon. She answers with Huihui’s abliterated Qwen3.5 4B at 4-bit through MLX. The first launch downloads about 2.4 GB from Hugging Face if it is not already cached. The ear and the voice download on first use too. Chat mode (`python -m vera.chat`) uses the same model and can search the web.

```bash
pip install -e ".[voice,mac,embed]"
python -m vera
```

She opens a window at <http://127.0.0.1:8765>. If that port is taken she tries the next ones, up to 8774, and prints the address she bound. Say “hey vera” or “Vera”, or type in the terminal or the window.

To start her at login:

```bash
python -m vera install
```

`python -m vera uninstall` removes that login item.

## Windows

She answers with Qwen 4 abliterated through Strata. The pack is Qwen4-35B-A3B Compact, the one made for a 16 GB graphics card. Voice (`python -m vera`) and chat (`python -m vera.chat`) both use the server this leaves at `http://127.0.0.1:8080`.

Run this once before the first launch. It installs Strata if it is missing and downloads about 34 GB into `models/qwen4-abliterated/`.

```bat
pip install -e ".[voice,windows,embed]"
python -m vera.setup_strata
python -m vera
```

The window, the wake phrase, and the terminal work the same way as on a Mac. Speech uses Kokoro when `models/kokoro-v1.0.onnx` and `models/voices-v1.0.bin` are present, and the Windows voice otherwise. Hearing uses faster-whisper, which downloads a small model on first use. Chat can search the web, and she can save a long answer under `data/notes/`.

```bat
python -m vera install
```

That writes a startup script. `python -m vera uninstall` removes it.

## Linux

Same language model as Windows: Qwen 4 abliterated through Strata. Install PortAudio so the microphone and speaker can open (`libportaudio2` on Debian and Ubuntu), then:

```bash
pip install -e ".[voice,windows,embed]"
python -m vera.setup_strata
python -m vera
```

`python -m vera.chat` uses that same server. The stock install still pulls the Windows extra for the microphone stack. Strata uses the NVIDIA card when the installer finds one.

Speech uses Kokoro when `kokoro-v1.0.onnx` and `voices-v1.0.bin` are in `models/`. Without those files she still prints each reply. Login install is only on macOS and Windows, so start her from the terminal.

## One line, and tests

`python -m vera once "what did I eat"` answers from memory without loading the language model.

```bash
pip install -e ".[dev]"
python -m pytest
```

## Settings

A `config.toml` next to `pyproject.toml` is optional. On Linux the profile name is still `windows`.

```toml
[voice]
wake_phrase = "hey vera"
hotkey = "<ctrl>+<shift>+<space>"

[profile.windows]
runtime = "strata"
model = "qwen4-abliterated"
context_tokens = 16384
```

`VERA_ROOT` points at the project folder. `VERA_NO_BROWSER=1` leaves the window closed. `VERA_NO_BRAIN=1` skips the language model. `VERA_HEADLESS=1` skips the menu-bar icon and waits in the terminal.
