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

Apple silicon. The language model, the ear, and the voice download from Hugging Face the first time she starts. That is several gigabytes, and a 16 GB Mac is the machine this build is aimed at.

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

She answers with a GGUF model through llama.cpp, using the GPU when that build of `llama-cpp-python` can see it. Put this file in `models/` before the first launch:

`models/gemma-4-12b-heretic-Q6_K.gguf`

It comes from the Hugging Face repo `culturerevolt/gemma-4-12b-heretic-abliterated-GGUF`.

```bat
pip install -e ".[voice,windows,embed]"
python -m vera
```

The window, the wake phrase, and the terminal work the same way as on a Mac. Speech uses Kokoro when `models/kokoro-v1.0.onnx` and `models/voices-v1.0.bin` are present, and the Windows voice otherwise. Hearing uses faster-whisper, which downloads a small model on first use.

```bat
python -m vera install
```

That writes a startup script. `python -m vera uninstall` removes it.

## Linux

Same language-model path as Windows. Install PortAudio so the microphone and speaker can open (`libportaudio2` on Debian and Ubuntu), then:

```bash
pip install -e ".[voice,windows,embed]"
python -m vera
```

Place `models/gemma-4-12b-heretic-Q6_K.gguf` first. The stock `llama-cpp-python` wheel runs on the CPU. A CUDA or Vulkan build of that package is what puts the model on a GPU.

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
model = "models/gemma-4-12b-heretic-Q6_K.gguf"
context_tokens = 16384
n_gpu_layers = -1
```

`VERA_ROOT` points at the project folder. `VERA_NO_BROWSER=1` leaves the window closed. `VERA_NO_BRAIN=1` skips the language model. `VERA_HEADLESS=1` skips the menu-bar icon and waits in the terminal.
