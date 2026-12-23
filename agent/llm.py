"""Small client for any OpenAI-compatible /chat/completions endpoint, with hard limits (stdlib only)."""

from __future__ import annotations

import http.client
import json
import queue
import threading
import time
import urllib.error
import urllib.request

from .settings import Settings

RETRY_CODES = (408, 409, 429, 500, 502, 503, 504, 529)
MIN_ANSWER_TOKENS = 1_000
MAX_WAIT = 30.0
MAX_REPLY_BYTES = 5_000_000


class LLMError(RuntimeError):
    """The model could not be used."""


class LimitReached(LLMError):
    """A token or time limit from config.txt was hit."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # never forward the API key elsewhere
        return None


class LLM:
    def __init__(self, settings: Settings, retry_wait: float = 3.0, say=lambda _: None) -> None:
        self.settings = settings
        self.retry_wait = retry_wait
        self.say = say
        self.tokens_in = 0
        self.tokens_out = 0
        self.cut_off = False
        self.deadline = time.monotonic() + settings.max_minutes * 60
        self._opener = urllib.request.build_opener(_NoRedirect())

    @property
    def tokens(self) -> int:
        return self.tokens_in + self.tokens_out

    def _seconds_left(self) -> float:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise LimitReached(f"time limit reached ({self.settings.max_minutes:g} minutes, MAX_MINUTES in config.txt)")
        return left

    def _request(self, body: bytes, headers: dict[str, str], timeout: float) -> dict:
        """One request in a side thread, so it can be abandoned on time and Ctrl+C always works."""
        done: queue.Queue = queue.Queue()

        def work() -> None:
            try:
                request = urllib.request.Request(f"{self.settings.base_url}/chat/completions", body, headers)
                with self._opener.open(request, timeout=timeout) as response:
                    done.put(json.loads(response.read(MAX_REPLY_BYTES)))
            except Exception as error:  # handed to the caller below
                done.put(error)

        threading.Thread(target=work, daemon=True).start()
        started = time.monotonic()
        next_note = 20
        while True:
            waited = time.monotonic() - started
            if waited >= timeout:
                raise TimeoutError(f"no answer within {timeout:.0f} seconds")
            try:
                result = done.get(timeout=min(0.5, timeout - waited))
            except queue.Empty:
                if waited >= next_note:
                    self.say(f"   ...still waiting for the model ({waited:.0f}s of {timeout:.0f}s)")
                    next_note += 20
                continue
            if isinstance(result, Exception):
                raise result
            return result

    def chat(self, system: str, user: str, max_output: int | None = None) -> str:
        limits = self.settings
        expected_in = (len(system) + len(user)) // 3  # deliberately high
        room = limits.max_total_tokens - self.tokens - expected_in
        if room < MIN_ANSWER_TOKENS:
            raise LimitReached(f"token limit reached ({self.tokens:,} used of {limits.max_total_tokens:,}, "
                               "MAX_TOTAL_TOKENS in config.txt)")
        headers = {"Content-Type": "application/json", "User-Agent": "vastra-agent/1.0"}
        if limits.api_key:
            headers["Authorization"] = f"Bearer {limits.api_key}"
        if limits.workspace_id:
            headers["anthropic-workspace-id"] = limits.workspace_id
        body = json.dumps({
            "model": limits.model,
            "max_completion_tokens": min(max_output or limits.max_output_tokens, room),
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }).encode()

        for attempt in range(limits.max_retries + 1):
            wait = self.retry_wait * 2 ** attempt
            try:
                data = self._request(body, headers, min(limits.request_timeout, self._seconds_left()))
                break
            except urllib.error.HTTPError as error:
                detail = error.read(2000).decode("utf-8", "replace")
                problem = f"model request failed ({error.code}): {detail[:400]}"
                if error.code not in RETRY_CODES:
                    raise LLMError(problem) from None
                try:
                    wait = max(wait, float(error.headers.get("Retry-After") or 0))
                except ValueError:
                    pass
            except (OSError, http.client.HTTPException, ValueError) as error:
                problem = f"model request failed: {error}"
                if isinstance(error, TimeoutError):
                    self.tokens_in += expected_in  # the provider may still charge for it
            if attempt == limits.max_retries:
                raise LLMError(f"{problem} (tried {attempt + 1} times)") from None
            wait = min(wait, MAX_WAIT, self._seconds_left()) if self.retry_wait else 0
            self.say(f"   {problem[:160]}. Retry {attempt + 1} of {limits.max_retries} in {wait:.0f}s...")
            time.sleep(wait)

        try:
            choice = data["choices"][0]
            text = str(choice["message"].get("content") or "")
        except (KeyError, IndexError, TypeError, AttributeError):
            raise LLMError("the model returned an unexpected response") from None
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        used_in = int(usage.get("prompt_tokens") or expected_in)
        used_out = int(usage.get("completion_tokens") or len(text) // 3)
        # Some providers report hidden thinking tokens only in the total.
        used_out = max(used_out, int(usage.get("total_tokens") or 0) - used_in)
        self.tokens_in += used_in
        self.tokens_out += used_out
        self.cut_off = choice.get("finish_reason") == "length"
        return text
