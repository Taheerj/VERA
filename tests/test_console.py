import threading

from vera.console import console_loop


def test_typed_lines_reach_vera_and_quit_stops_the_loop():
    seen = []
    stop = threading.Event()
    lines = iter(["My weight is 82.4 kilos", "quit"])

    def readline(_prompt: str) -> str:
        return next(lines)

    def handle(text: str) -> str:
        seen.append(text)
        return "Logged 82.4 kilograms."

    console_loop(stop, handle, readline=readline, write=lambda *_args, **_kwargs: None)
    assert seen == ["My weight is 82.4 kilos"]
    assert stop.is_set()


def test_ctrl_d_stops_without_a_turn():
    stop = threading.Event()

    def readline(_prompt: str) -> str:
        raise EOFError

    console_loop(stop, lambda _text: None, readline=readline, write=lambda *_a, **_k: None)
    assert stop.is_set()
