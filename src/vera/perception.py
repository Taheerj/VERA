class Perception:
    """Microphone now. A camera can be added later without changing the scheduler."""

    def snapshot(self) -> dict:
        return {"microphone": "open", "camera": None}
