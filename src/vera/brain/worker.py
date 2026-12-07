from __future__ import annotations

import json
import re
import sys
import threading
import traceback


def _count(tokenizer, text: str) -> int:
    if tokenizer is None:
        return max(1, (len(text) + 2) // 3)
    try:
        return len(tokenizer.encode(text))
    except Exception:
        pass
    try:
        encoded = tokenizer.encode(text)
        if isinstance(encoded, list):
            return len(encoded)
    except Exception:
        return max(1, (len(text) + 2) // 3)
    return max(1, (len(text) + 2) // 3)


def _close_thinking(prompt: str) -> str:
    """Qwen keeps writing inside an open think block. Close it so she answers."""
    trimmed = prompt.rstrip()
    if trimmed.endswith("<think>"):
        return trimmed[: -len("<think>")] + "<think>\n\n</think>\n\n"
    return prompt


def _strip_think(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def _prompt(tokenizer, messages: list[dict]) -> str:
    try:
        rendered = tokenizer.apply_chat_template(
            messages,
            add_generation_prompt=True,
            tokenize=False,
            enable_thinking=False,
        )
    except TypeError:
        rendered = tokenizer.apply_chat_template(
            messages,
            add_generation_prompt=True,
            tokenize=False,
        )
    return _close_thinking(str(rendered))


def _rule_line(line: str) -> int:
    """How many dashes, equals, underscores, or stars a separator line holds."""
    stripped = line.strip()
    if not stripped:
        return 0
    marks = 0
    for char in stripped:
        if char in "-_=*":
            marks += 1
        elif char not in " \t":
            return 0
    return marks


def drop_rules(text: str) -> str:
    """Remove markdown rules. A long row of dashes was eating the reply."""
    kept = []
    for line in text.split("\n"):
        if _rule_line(line) >= 3:
            continue
        kept.append(re.sub(r"([-_=*])\1{11,}", "", line))
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(kept))
    return cleaned.strip()


def stuck_on_a_rule(text: str) -> bool:
    """True once a separator runs long, or a second rule line starts."""
    if re.search(r"([-_=*])\1{11,}", text):
        return True
    rules = 0
    for line in text.split("\n"):
        if _rule_line(line) >= 3:
            rules += 1
            if rules >= 2:
                return True
    return False


def reply_room(max_tokens: int, context_tokens: int, prompt_tokens: int) -> int:
    """A negative budget means she writes until the context window is full."""
    if max_tokens >= 0:
        return max_tokens
    return max(32, int(context_tokens) - int(prompt_tokens) - 16)


class Loaded:
    def __init__(self) -> None:
        self.runtime = ""
        self.model = None
        self.tokenizer = None
        self.llm = None
        self.context_tokens = 8192

    def complete(self, messages: list[dict], max_tokens: int) -> str:
        if self.runtime == "mlx":
            return self._mlx_complete(messages, max_tokens)
        assert self.llm is not None
        limit = max(32, self.context_tokens // 2) if max_tokens < 0 else max_tokens
        result = self.llm.create_chat_completion(
            messages=messages,
            max_tokens=limit,
            temperature=0.7,
            top_p=0.8,
            top_k=20,
            repeat_penalty=1.1,
        )
        return drop_rules(_strip_think(str(result["choices"][0]["message"]["content"] or "")))

    def _mlx_complete(self, messages: list[dict], max_tokens: int) -> str:
        pieces: list[str] = []
        working = list(messages)
        for _ in range(6):
            prompt = _prompt(self.tokenizer, working)
            prompt_tokens = _count(self.tokenizer, prompt)
            if prompt_tokens + 64 >= self.context_tokens and pieces:
                break
            text, reason = _mlx_generate(self.model, self.tokenizer, prompt, reply_room(max_tokens, self.context_tokens, prompt_tokens))
            text = _strip_think(text)
            if not text:
                break
            pieces.append(drop_rules(text))
            if max_tokens >= 0 or reason != "length" or stuck_on_a_rule(text):
                break
            working = [
                *messages,
                {"role": "assistant", "content": "".join(pieces)},
                {
                    "role": "user",
                    "content": "Continue exactly where you stopped. Do not repeat what you already wrote.",
                },
            ]
        return "".join(pieces).strip()


def _mlx_generate(model, tokenizer, prompt: str, max_tokens: int) -> tuple[str, str]:
    from mlx_lm import stream_generate
    from mlx_lm.sample_utils import make_logits_processors, make_sampler

    # Qwen's non-thinking settings. Greedy decoding copies the previous reply.
    parts: list[str] = []
    reason = "stop"
    for response in stream_generate(
        model,
        tokenizer,
        prompt=prompt,
        max_tokens=max_tokens,
        sampler=make_sampler(temp=0.7, top_p=0.8, top_k=20),
        logits_processors=make_logits_processors(presence_penalty=1.5, presence_context_size=512),
    ):
        if response.text:
            parts.append(response.text)
            if stuck_on_a_rule("".join(parts)):
                reason = "stop"
                break
        if response.finish_reason:
            reason = response.finish_reason
    return "".join(parts), reason


def _brief(exc: Exception) -> str:
    text = f"{type(exc).__name__}: {exc}".splitlines()[0].strip()
    return text[:300]


_report = None
_progress_armed = False


def _say(text: str) -> None:
    if _report is not None:
        _report({"progress": text})


def _size(amount: float) -> str:
    if amount >= 1_000_000_000:
        return f"{amount / 1_000_000_000:.1f} GB"
    if amount >= 1_000_000:
        return f"{amount / 1_000_000:.0f} MB"
    return f"{max(0.0, amount) / 1000:.0f} KB"


def download_progress(
    done: float,
    total: float,
    label: str = "Downloading the model",
    rate: float | None = None,
) -> str | None:
    if total <= 0:
        return None
    percent = min(100, int(done * 100 / total))
    text = f"thinking  {label}, {percent}%, {_size(done)} of {_size(total)}"
    if rate is not None:
        text += f", {_size(rate)}/s"
    return text


def _arm_progress() -> None:
    global _progress_armed
    if _progress_armed:
        return
    import mlx_lm.utils as mlx_utils
    from huggingface_hub.utils.tqdm import tqdm as hf_tqdm

    original = mlx_utils.snapshot_download

    class ProgressTqdm(hf_tqdm):
        def __init__(self, *args, **kwargs):
            kwargs["disable"] = True
            super().__init__(*args, **kwargs)
            self._last_text = ""

        def update(self, n=1):
            shown = super().update(n)
            self._publish()
            return shown

        def _publish(self) -> None:
            desc = str(getattr(self, "desc", "") or "").lower()
            if "reconstruct" in desc or "saving" in desc:
                label = "Saving the model"
            else:
                label = "Downloading the model"
            text = download_progress(float(self.n or 0), float(self.total or 0), label)
            if text is None or text == self._last_text:
                return
            self._last_text = text
            _say(text)

    def snapshot_download(*args, **kwargs):
        kwargs.setdefault("tqdm_class", ProgressTqdm)
        path = original(*args, **kwargs)
        _say("thinking  Loading the model into memory")
        return path

    mlx_utils.snapshot_download = snapshot_download
    _progress_armed = True


def _mlx_load(model_id: str):
    import os

    os.environ["HF_HUB_DISABLE_XET"] = "1"
    from mlx_lm import load
    from mlx_lm.utils import MODEL_REMAPPING

    # Text-only Qwen3.5 packs use this type. mlx-lm implements them as qwen3_5.
    MODEL_REMAPPING.setdefault("qwen3_5_text", "qwen3_5")
    _arm_progress()
    _say("thinking  Downloading the model")
    _resume_weights(model_id)
    return load(model_id)


def _resume_weights(model_id: str) -> None:
    """Continue a weight file that a previous launch left unfinished."""
    import os

    from huggingface_hub import HfApi, hf_hub_url
    from huggingface_hub.constants import HF_HUB_CACHE
    from huggingface_hub.file_download import repo_folder_name

    info = HfApi().model_info(model_id, files_metadata=True)
    folder = os.path.join(HF_HUB_CACHE, repo_folder_name(repo_id=model_id, repo_type="model"), "blobs")
    os.makedirs(folder, exist_ok=True)
    for sibling in info.siblings or []:
        lfs = sibling.lfs
        if lfs is None or not lfs.sha256 or not lfs.size:
            continue
        destination = os.path.join(folder, lfs.sha256)
        if os.path.isfile(destination) and os.path.getsize(destination) == lfs.size:
            continue
        partial = _largest_partial(folder, lfs.sha256)
        _download_range(hf_hub_url(model_id, sibling.rfilename), partial, lfs.size)
        os.replace(partial, destination)
        _drop_partials(folder, lfs.sha256)


def _largest_partial(folder: str, etag: str) -> str:
    import os

    best = ""
    best_size = -1
    prefix = etag + "."
    for name in os.listdir(folder):
        if not name.startswith(prefix) or not name.endswith(".incomplete"):
            continue
        path = os.path.join(folder, name)
        size = os.path.getsize(path)
        if size > best_size:
            best = path
            best_size = size
    stable = os.path.join(folder, etag + ".partial")
    if best and best != stable:
        if os.path.exists(stable):
            os.remove(stable)
        os.replace(best, stable)
    elif not best:
        return stable
    else:
        stable = best
    _drop_partials(folder, etag, keep=stable)
    return stable


def _drop_partials(folder: str, etag: str, keep: str = "") -> None:
    import os

    prefix = etag + "."
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if path == keep:
            continue
        if name.startswith(prefix) and (name.endswith(".incomplete") or name.endswith(".partial")):
            try:
                os.remove(path)
            except OSError:
                pass


def _download_range(url: str, path: str, total: int) -> None:
    import os
    import time
    import urllib.error
    import urllib.request

    last_error: Exception | None = None
    for attempt in range(8):
        done = os.path.getsize(path) if os.path.exists(path) else 0
        if done > total:
            os.remove(path)
            done = 0
        if done == total:
            text = download_progress(done, total)
            if text:
                _say(text)
            return
        headers = {"User-Agent": "vera"}
        if done:
            headers["Range"] = f"bytes={done}-"
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                status = int(getattr(response, "status", 200))
                if done and status != 206:
                    os.remove(path)
                    continue
                started = time.monotonic()
                base = done if status == 206 else 0
                if status != 206:
                    done = 0
                noted = 0.0
                with open(path, "ab" if status == 206 else "wb") as handle:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        handle.write(chunk)
                        done += len(chunk)
                        now = time.monotonic()
                        if now - noted >= 1 or done >= total:
                            elapsed = max(now - started, 0.001)
                            text = download_progress(done, total, rate=(done - base) / elapsed)
                            if text:
                                _say(text)
                            noted = now
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            time.sleep(min(8, 2**attempt))
            continue
        if os.path.isfile(path) and os.path.getsize(path) == total:
            return
    raise RuntimeError(f"The download stopped at {os.path.getsize(path) if os.path.exists(path) else 0} of {total} bytes. {last_error or ''}")


def _load(request: dict) -> Loaded:
    loaded = Loaded()
    runtime = request["runtime"]
    model_id = request["model"]
    loaded.runtime = runtime
    loaded.context_tokens = max(512, int(request.get("context_tokens") or 8192))
    if runtime == "mlx":
        try:
            model, tokenizer = _mlx_load(model_id)
        except Exception as first:
            fallback = request.get("fallback_model")
            if not fallback or fallback == model_id:
                raise
            try:
                model, tokenizer = _mlx_load(fallback)
            except Exception as second:
                raise RuntimeError(
                    f"Could not load {model_id} ({_brief(first)}). "
                    f"Fallback {fallback} also failed ({_brief(second)})."
                ) from second
        loaded.model = model
        loaded.tokenizer = tokenizer
        return loaded
    from llama_cpp import Llama

    kwargs = {
        "model_path": model_id,
        "n_ctx": int(request.get("context_tokens") or 8192),
        "n_gpu_layers": int(request.get("n_gpu_layers") or -1),
        "verbose": False,
    }
    try:
        loaded.llm = Llama(**kwargs, type_k=8, type_v=8)
    except TypeError:
        loaded.llm = Llama(**kwargs)
    return loaded


def _exit_if_orphaned() -> None:
    import os
    import time

    parent = os.getppid()
    while True:
        time.sleep(1)
        current = os.getppid()
        if current == 1 or current != parent:
            os._exit(0)


def main() -> int:
    global _report
    threading.Thread(target=_exit_if_orphaned, name="vera-parent", daemon=True).start()
    real_stdout = sys.stdout
    sys.stdout = sys.stderr

    def emit(payload: dict) -> None:
        real_stdout.write(json.dumps(payload) + "\n")
        real_stdout.flush()

    _report = emit
    loaded: Loaded | None = None
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            emit({"error": str(exc)})
            continue
        cmd = request.get("cmd")
        try:
            if cmd == "load":
                loaded = _load(request)
                emit({"ready": True})
            elif cmd == "count":
                tokenizer = loaded.tokenizer if loaded else None
                emit({"tokens": _count(tokenizer, str(request.get("text") or ""))})
            elif cmd == "complete":
                if loaded is None:
                    emit({"error": "The model is not loaded."})
                    continue
                text = loaded.complete(request.get("messages") or [], int(request.get("max_tokens") or 256))
                emit({"text": text})
            else:
                emit({"error": f"Unknown command {cmd}"})
        except Exception as exc:
            if cmd == "load":
                emit({"ready": False, "error": f"{type(exc).__name__}: {exc}"})
                return 1
            traceback.print_exc(file=sys.stderr)
            emit({"error": f"{type(exc).__name__}: {exc}"})
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        import os

        os._exit(1)
