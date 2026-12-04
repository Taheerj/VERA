from __future__ import annotations

import threading

from vera.activity import note


class Status:
    def __init__(self) -> None:
        self.state = "listening"
        self.listeners: list = []

    def set(self, state: str, detail: str = "") -> None:
        self.state = state
        for listener in list(self.listeners):
            try:
                listener(state)
            except Exception:
                continue
        message = state if not detail else f"{state}  {detail}"
        note(message)


def run_tray(status: Status, stop: threading.Event) -> None:
    try:
        import pystray
        from PIL import Image
    except Exception:
        while not stop.is_set():
            stop.wait(0.5)
        return

    colors = {
        "listening": (70, 110, 160),
        "thinking": (180, 140, 60),
        "speaking": (70, 150, 110),
    }

    def image(state: str) -> Image.Image:
        return Image.new("RGB", (64, 64), colors.get(state, colors["listening"]))

    icon = pystray.Icon("VERA", image("listening"), "VERA — listening")

    def update(state: str) -> None:
        icon.icon = image(state)
        icon.title = f"VERA — {state}"

    status.listeners.append(update)

    def quit_app(icon_obj, _item) -> None:
        stop.set()
        icon_obj.stop()

    icon.menu = pystray.Menu(pystray.MenuItem("Quit VERA", quit_app))

    def watch_stop() -> None:
        stop.wait()
        icon.stop()

    threading.Thread(target=watch_stop, daemon=True).start()
    icon.run()
