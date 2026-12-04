from __future__ import annotations

import sys
import threading

QUIT = {"quit", "/quit", ":quit", "exit"}


def console_loop(stop: threading.Event, handle, readline=input, write=print) -> None:
    """Read typed lines from the terminal and pass each one to VERA."""
    write("VERA is listening. Type a message and press enter. Ctrl-D quits.", flush=True)
    while not stop.is_set():
        try:
            line = readline("you> ")
        except EOFError:
            stop.set()
            return
        if line is None:
            stop.set()
            return
        text = line.strip()
        if not text:
            continue
        if text.lower() in QUIT:
            stop.set()
            return
        handle(text)


def stdin_is_terminal() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()
