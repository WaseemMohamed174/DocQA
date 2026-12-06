# ============== [LLM CLIENTS] ==============
# ONE real implementation (OllamaClient through the official ollama-python library,
# FR-03) behind ONE factory (FR-01); MockClient exists for tests only. GGUF,
# llama-cpp-python and Qwen do not exist in v3.0 (FR-07, R7.Q1-Q4).
#
# C23 (F04) hardening:
# - the factory CACHES one OllamaClient per (host, num_ctx, model) - every health poll,
#   /api/models and ask used to build two fresh Clients that were never closed;
# - the short-timeout probe client is built LAZILY (C22) and close() releases the
#   HTTP pools of evicted/stale clients;
# - the think=False rejection memory is per (host, model) with a strict rejection
#   check - one stubborn model no longer disables think for every daemon;
# - a missing model is decided by the daemon's HTTP status (404) first;
# - transport failures raise LLMUnavailableError (503, one clean line).

import threading
import time
from dataclasses import dataclass

from core.config import load_selected_model
from core.errors import LLMUnavailableError, ModelNotInstalledError
from core.logging import get_logger, silence_noisy_loggers
from database.queries.app_state import app_state_get
from services import live_metrics
from shared.constants import (
    DEFAULT_NUM_CTX,
    LFM3_MODEL_PREFIX,
    LFM3_TAG_PATTERN,
    LLM_THINK_EXTRA_TOKENS,
    LLM_TIMEOUT_S,
    OLLAMA_PROBE_TIMEOUT_S,
    WORKER_STATE_KEY,
)

logger = get_logger("llm")

SYSTEM_ROLE = "system"
USER_ROLE = "user"

# ------------------------------------------------------------------ C23: think memory
_THINK_LOCK = threading.Lock()
_THINK_UNSUPPORTED: dict[tuple[str, str], str] = {}   # (host, model) -> rejection line

# ------------------------------------------------------------------ C35: CPU fallback memory
# Some machines (an integrated GPU behind Vulkan, a stuck GPU discovery) make the daemon
# hang or spend a minute+ loading even a small model, while the very same model answers in
# seconds on CPU. The app cannot set the daemon's environment (it runs as the user's own
# service), so the CLIENT adapts: after a TIMEOUT on a (host, model) the next requests carry
# num_gpu=0 (CPU inference). Remembered per (host, model) for this process only - nothing
# is persisted, a healthy GPU machine never sees a timeout and is never downgraded.
_CPU_LOCK = threading.Lock()
_CPU_FALLBACK: set[tuple[str, str]] = set()

# ------------------------------------------------------------------ C23: client cache
_CLIENT_CACHE_LOCK = threading.Lock()
_CLIENT_CACHE: dict[tuple[str, int, str], "OllamaClient"] = {}
CLIENT_CACHE_MAX = 4   # a run touches a handful of (host, num_ctx, model) combos

# httpx transport exceptions surface through the ollama client; the class NAMES decide
# (importing httpx here is banned by the no-raw-HTTP security rule FR-03). The library
# (0.6.x) wraps httpx.ConnectError as the builtin ConnectionError; timeouts pass RAW.
_TRANSPORT_CLASS_NAMES = (
    "ConnectionError", "ConnectError", "ConnectTimeout", "ReadTimeout", "WriteTimeout",
    "PoolTimeout", "RemoteProtocolError", "TransportError", "TimeoutException",
)


@dataclass
class AskResult:
    """The ask_json contract: the raw text PLUS the token metadata the Stats tab needs
    (FR-30 - tokens/sec comes from the Ollama response metadata)."""

    text: str
    tokens_generated: int
    tokens_per_sec: float
    thinking: str = ""   # v2.0.0 (point 7): the model's reasoning for THIS call ("" = none exposed)
    done_reason: str = ""   # Ollama's done_reason: "stop" = finished, "length" = cut by num_predict


class LLMClient:
    def ask_json(self, system_prompt: str, user_prompt: str, max_tokens: int,
                 temperature: float, json_mode: bool = True,
                 json_schema: dict | None = None, think: bool = False) -> AskResult:
        raise NotImplementedError

    def health(self) -> bool:
        raise NotImplementedError

    def describe(self) -> str:
        raise NotImplementedError

    # v2: model warm-up. Clients without a daemon (the mock) are always "loaded".
    def model_loaded(self) -> bool:
        return True

    def loaded_quiet(self) -> bool:
        """Is the model in the daemon's memory RIGHT NOW? No logging - the UI dot polls this."""
        return True

    def warm_up(self) -> None:
        return None


def metadata_to_stats(tokens: int, duration_ns: float) -> tuple[int, float]:
    """Ollama response metadata (eval_count / eval_duration) -> (tokens, tokens_per_sec)."""
    per_sec = tokens / (duration_ns / 1_000_000_000) if duration_ns > 0 and tokens > 0 else 0.0
    return tokens, round(per_sec, 2)


class OllamaClient(LLMClient):
    def __init__(self, model: str, host: str, num_ctx: int = DEFAULT_NUM_CTX):
        from ollama import Client
        self.model = model
        self.host = _normalize_host(host)
        self.num_ctx = num_ctx
        self.closed = False
        # the per-call timeout is LLM_TIMEOUT_S (120s): a real CPU call for a capped
        # prompt fits comfortably - a STUCK daemon fails fast instead of hogging the
        # one-worker pipeline for minutes (FR-04). C33 (D15): the configured seconds
        # are kept on the client so the TIMEOUT message names the real number.
        self.timeout_s = float(LLM_TIMEOUT_S)
        self.client = Client(host=self.host, timeout=self.timeout_s)
        self._probe = None   # C23: the SHORT-timeout probe client builds on first use

    @property
    def probe_client(self):
        """C22/C23: the SHORT-timeout client for list/health probes, built on FIRST
        use - a cached client that only ever chats never pays for it. With an
        unreachable host a 120 s connect wait blanked the whole Settings tab and froze
        the model badge (C22); probes must fail in OLLAMA_PROBE_TIMEOUT_S."""
        if self._probe is None:
            from ollama import Client
            self._probe = Client(host=self.host, timeout=float(OLLAMA_PROBE_TIMEOUT_S))
        return self._probe

    def ask_json(self, system_prompt: str, user_prompt: str, max_tokens: int,
                 temperature: float, json_mode: bool = True,
                 json_schema: dict | None = None, think: bool = False) -> AskResult:
        started = time.monotonic()
        kwargs: dict = {
            "model": self.model,
            "messages": [
                {"role": SYSTEM_ROLE, "content": system_prompt},
                {"role": USER_ROLE, "content": user_prompt},
            ],
            "options": {
                "num_ctx": self.num_ctx,          # FR-04: every request carries num_ctx
                "temperature": temperature,
                "num_predict": max_tokens,
            },
            "keep_alive": "10m",  # the pipeline calls the model back-to-back - no reloads
        }
        if json_schema is not None:
            # Structured outputs: the daemon constrains the decode to the SCHEMA (shape,
            # not just "valid JSON") - a small model can no longer drift to a wrong shape.
            kwargs["format"] = json_schema
        elif json_mode:
            kwargs["format"] = "json"  # the daemon constrains the decode: valid JSON first try
        with _CPU_LOCK:
            if (self.host, self.model) in _CPU_FALLBACK:
                kwargs["options"]["num_gpu"] = 0   # C35: stay on CPU once a timeout showed the GPU path hangs
        live_metrics.call_started(think)
        try:
            try:
                response = self._chat(kwargs, think)
            except LLMUnavailableError:
                raise
            except Exception as error:
                if json_schema is not None and _is_schema_rejection(error):
                    # an old daemon that does not know schema formats: plain JSON mode
                    logger.warning("daemon rejected the JSON-schema format (%s) - "
                                   "falling back to format=json", " ".join(str(error).split())[:160])
                    kwargs["format"] = "json"
                    response = self._chat(kwargs, think)
                else:
                    raise
        except LLMUnavailableError:
            live_metrics.call_finished(0, 0.0)
            raise
        except Exception as error:
            live_metrics.call_finished(0, 0.0)
            if _is_transport_error(error):
                # C33 (D15): a TIMEOUT and a REFUSED connection are different failures -
                # the old code gave both the "not reachable" line, which sent the owner
                # chasing a daemon that was up but slow/busy. Same error type, same 503
                # envelope, same retryability rule - only the sentence differs.
                if _is_timeout_error(error):
                    with _CPU_LOCK:
                        first = (self.host, self.model) not in _CPU_FALLBACK
                        _CPU_FALLBACK.add((self.host, self.model))
                    if first:
                        logger.warning("llm timeout for %s@%s - retrying on CPU (num_gpu=0)",
                                       self.model, self.host)
                    raise LLMUnavailableError(_timeout_message(self.timeout_s),
                                              retryable=True) from error
                raise LLMUnavailableError(_unreachable_message(self.host),
                                          retryable=False) from error
            raise
        tokens, per_sec = metadata_to_stats(
            int(response.get("eval_count") or 0), float(response.get("eval_duration") or 0)
        )
        live_metrics.call_finished(tokens, per_sec)
        wall = time.monotonic() - started
        thinking_text = _thinking_of(response)
        content_text = response["message"]["content"]
        done_reason = str(_field(response, "done_reason") or "")
        logger.info("llm call: model=%s json=%s tokens=%d rate=%.1f tok/s dur=%.1fs%s",
                    self.model, bool(json_mode), tokens, per_sec, wall,
                    " think=True" if think else "")
        # WHERE did the wall time go? load = model (re)load, prompt = reading the prompt
        # (CPU "prefill"), eval = writing tokens. A big `load` on a call that was NOT the first
        # means Ollama reloaded the model (a different num_ctx / num_gpu than the loaded one).
        total_ollama = _seconds(response, "total_duration")
        logger.info(
            "llm timing: model=%s num_ctx=%d num_gpu=%s load=%.1fs prompt=%d tok in %.1fs "
            "eval=%d tok in %.1fs total_ollama=%.1fs wall=%.1fs other=%.1fs done=%s "
            "content=%d chars thinking=%d chars num_predict=%s",
            self.model, self.num_ctx, kwargs["options"].get("num_gpu", "auto"),
            _seconds(response, "load_duration"),
            int(_field(response, "prompt_eval_count") or 0), _seconds(response, "prompt_eval_duration"),
            tokens, _seconds(response, "eval_duration"),
            total_ollama, wall, max(0.0, wall - total_ollama) if total_ollama else 0.0,
            done_reason or "?", len(content_text), len(thinking_text),
            kwargs["options"].get("num_predict"))
        if done_reason == "length":
            logger.warning(
                "llm answer CUT by num_predict=%s: the model wrote %d tokens (%d chars of thinking, "
                "%d chars of answer) before it could finish%s",
                kwargs["options"].get("num_predict"), tokens, len(thinking_text), len(content_text),
                " - the reasoning used the budget" if think and len(thinking_text) > len(content_text) else "")
        return AskResult(
            text=content_text,
            tokens_generated=tokens,
            tokens_per_sec=per_sec,
            thinking=thinking_text,
            done_reason=done_reason,
        )

    def _chat(self, kwargs: dict, want_think: bool = False) -> dict:
        """chat() with think=False: a thinking model would spend num_predict (and wall
        time) on hidden reasoning we never asked for. C23: the rejection is remembered
        PER (host, model) - never globally - and only a REAL think rejection (not any
        error that happens to contain the word) flips it."""
        key = (self.host, self.model)
        with _THINK_LOCK:
            disabled = key in _THINK_UNSUPPORTED
        if disabled:
            if want_think:
                live_metrics.set_think_mode("unsupported")
            return self._stream(kwargs)
        if want_think:
            return self._chat_with_thinking(kwargs, key)
        try:
            return self._stream(kwargs, think=False)
        except Exception as error:
            if _model_not_found(error):
                # C17 (1.3) + C23 (2c): a typed, human-readable error - decided by the
                # daemon's HTTP status first, text as fallback only
                raise ModelNotInstalledError(
                    f"model '{self.model}' is not installed - run: ollama pull {self.model}"
                ) from error
            if not _is_think_rejection(error):
                raise
            with _THINK_LOCK:
                _THINK_UNSUPPORTED[key] = " ".join(str(error).split())[:200]
            logger.info("daemon rejected think=False for %s@%s - continuing without it",
                        self.model, self.host)
            return self._stream(kwargs)

    def _chat_with_thinking(self, kwargs: dict, key: tuple[str, str]) -> dict:
        """v2.0.0 (point 7): question generation asks the daemon to THINK and streams the
        reasoning to live_metrics. The reasoning gets its own num_predict headroom so it
        never eats the answer budget. A daemon that says the model cannot think is
        remembered per (host, model) - exactly like the think=False memory - and the call
        continues without it (the UI then shows the raw output instead of reasoning)."""
        options = kwargs["options"]
        answer_budget = options["num_predict"]
        options["num_predict"] = answer_budget + LLM_THINK_EXTRA_TOKENS
        live_metrics.set_think_mode("on")
        try:
            return self._stream(kwargs, think_cap=LLM_THINK_EXTRA_TOKENS, think=True)
        except Exception as error:
            if _model_not_found(error):
                raise ModelNotInstalledError(
                    f"model '{self.model}' is not installed - run: ollama pull {self.model}"
                ) from error
            if _is_transport_error(error):
                raise
            if _is_think_rejection(error):
                with _THINK_LOCK:
                    _THINK_UNSUPPORTED[key] = " ".join(str(error).split())[:200]
                logger.info("daemon rejected think=True for %s@%s - continuing without it",
                            self.model, self.host)
            else:
                # some daemons refuse thinking combined with a structured format: never
                # fail the run for it - answer without reasoning this once
                logger.warning("think=True failed (%s) - retrying without reasoning",
                               " ".join(str(error).split())[:160])
            live_metrics.set_think_mode("unsupported")
            options["num_predict"] = answer_budget
            return self._stream(kwargs)

    def _stream(self, kwargs: dict, think_cap: int = 0, **extra) -> dict:
        """chat(stream=True): every streamed chunk feeds the live token counter; the
        text is joined and the LAST chunk (done=true) carries the exact eval_count /
        eval_duration (Ollama usage metrics). A client/test double that answers with one
        complete response instead of a stream is accepted unchanged."""
        result = self.client.chat(stream=True, **extra, **kwargs)
        if not hasattr(result, "__next__"):
            return result   # a complete response (non-stream double) - same contract
        parts: list[str] = []
        thought: list[str] = []
        final: dict = {}
        thought_chunks = 0
        started = time.monotonic()
        capped = False
        switched = False
        for piece in result:
            message = piece.get("message") if hasattr(piece, "get") else piece["message"]
            content = (message.get("content") if hasattr(message, "get") else None) or ""
            reasoning = (message.get("thinking") if hasattr(message, "get") else None) or ""
            if reasoning:
                thought_chunks += 1
                thought.append(reasoning)
                live_metrics.thinking_chunk(reasoning)   # plain text only - the UI uses textContent
                live_metrics.chunk(1)
            if content:
                parts.append(content)
                live_metrics.raw_chunk(content)
                live_metrics.chunk(1)
            if piece.get("done"):
                final = piece
            if live_metrics.restart_requested():
                # the owner confirmed a Thinking-mode flip: stop THIS call now; the generation
                # loop starts the same question again from its beginning in the new mode
                switched = True
                logger.info("thinking switch confirmed - stopping the current call (%d tokens so far)",
                            len(thought) + len(parts))
                try:
                    result.close()
                except Exception:
                    pass
                break
            if think_cap and not parts and thought_chunks > think_cap:
                # the reasoning alone used the headroom it was given: letting it go on would
                # cut the JSON answer (done=length, empty content). Stop NOW; the caller retries
                # this call without thinking so the whole budget goes to the answer.
                capped = True
                logger.info("thinking cap hit: %d reasoning chunks and no answer yet - stopping "
                               "the stream (the next attempt runs without thinking)", thought_chunks)
                try:
                    result.close()
                except Exception:
                    pass
                break
        if switched:
            final = {"eval_count": len(thought) + len(parts),
                     "eval_duration": int((time.monotonic() - started) * 1e9),
                     "done_reason": "switch_restart"}
        elif capped:
            final = {"eval_count": thought_chunks, "eval_duration": int((time.monotonic() - started) * 1e9),
                     "done_reason": "think_limit"}
        return {
            "thinking": "".join(thought),
            "message": {"content": "".join(parts)},
            "eval_count": final.get("eval_count") or 0,
            "eval_duration": final.get("eval_duration") or 0,
            # timing fields Ollama reports on the last chunk (nanoseconds) - logged per call
            "load_duration": final.get("load_duration") or 0,
            "prompt_eval_count": final.get("prompt_eval_count") or 0,
            "prompt_eval_duration": final.get("prompt_eval_duration") or 0,
            "total_duration": final.get("total_duration") or 0,
            "done_reason": final.get("done_reason") or "",
        }

    def health(self) -> bool:
        try:
            self.probe_client.list()
            return True
        except Exception as exc:
            logger.warning("ollama health probe failed: %s", exc)
            return False

    def loaded_quiet(self) -> bool:
        """GET /api/ps without any logging: the model badge dot asks this every few seconds
        (green = the model sits in memory, red pulse = not loaded / unloaded after keep_alive).
        Any probe failure answers False."""
        try:
            response = self.probe_client.ps()
        except Exception:
            return False
        for item in _field(response, "models") or []:
            name = _field(item, "model") or _field(item, "name")
            if _same_model(name, self.model):
                return True
        return False

    def model_loaded(self) -> bool:
        """True when the daemon already holds the model in memory (GET /api/ps). Any probe
        failure answers False - the warm-up call then surfaces the real error.
        The answer is LOGGED with the context the daemon loaded it with: a model held with a
        different context than num_ctx is reloaded by the next call (a silent, minutes-long
        'cold start' that this check alone cannot see)."""
        try:
            response = self.probe_client.ps()
        except Exception as error:
            logger.info("model check: /api/ps failed (%s) - treating %s as not loaded",
                        " ".join(str(error).split())[:120], self.model)
            return False
        items = _field(response, "models") or []
        for item in items:
            name = _field(item, "model") or _field(item, "name")
            if _same_model(name, self.model):
                loaded_ctx = _field(item, "context_length")
                vram, size = _field(item, "size_vram"), _field(item, "size")
                where = "GPU share unknown"
                try:
                    if size:
                        where = f"{round(100 * float(vram or 0) / float(size))}% on GPU"
                except (TypeError, ValueError, ZeroDivisionError):
                    pass
                logger.info("model check: %s is already loaded (context=%s, DocQA asks num_ctx=%d, %s)",
                            self.model, loaded_ctx if loaded_ctx else "not reported by this Ollama",
                            self.num_ctx, where)
                if loaded_ctx and int(loaded_ctx) != int(self.num_ctx):
                    logger.warning(
                        "model check: %s is held with context=%s but DocQA asks num_ctx=%d - Ollama "
                        "will RELOAD it on the first call (expect a long wait with 0 tokens). Make "
                        "the two match to avoid the reload.", self.model, loaded_ctx, self.num_ctx)
                return True
        logger.info("model check: %s is not loaded yet (num_ctx=%d) - a warm-up call will load it",
                    self.model, self.num_ctx)
        return False

    def warm_up(self) -> None:
        """Load the model into memory with an empty prompt (no tokens generated). Errors map to
        the same typed errors as a normal call. The load time is logged (wall clock + what
        Ollama itself reports as load_duration)."""
        started = time.monotonic()
        options = {"num_ctx": self.num_ctx}
        with _CPU_LOCK:
            if (self.host, self.model) in _CPU_FALLBACK:
                options["num_gpu"] = 0   # same options as the real calls - otherwise Ollama reloads again
        logger.info("model load: started for %s (options=%s)", self.model, options)
        try:
            response = self.client.generate(model=self.model, prompt="", keep_alive="10m",
                                            options=options)
        except Exception as error:
            logger.warning("model load: FAILED for %s after %.1fs: %s", self.model,
                           time.monotonic() - started, " ".join(str(error).split())[:200])
            if _model_not_found(error):
                raise ModelNotInstalledError(
                    f"model {self.model} is not installed - run: ollama pull {self.model}") from error
            if _is_timeout_error(error):
                raise LLMUnavailableError(_timeout_message(self.timeout_s), retryable=True) from error
            if _is_transport_error(error):
                raise LLMUnavailableError(_unreachable_message(self.host)) from error
            raise
        logger.info("model load: %s ready in %.1fs wall (Ollama load_duration=%.1fs, options=%s)",
                    self.model, time.monotonic() - started, _seconds(response, "load_duration"), options)

    def list_models(self) -> list[str]:
        """Tags from the daemon, tolerant of the installed ollama-lib version: older
        versions return subscriptable pydantic objects, newer ones plain dicts; a
        nameless entry is skipped instead of crashing /api/models."""
        response = self.probe_client.list()
        if hasattr(response, "models"):
            items = response.models
        elif isinstance(response, dict):
            items = response.get("models", [])
        else:
            items = response["models"]
        tags: list[str] = []
        for item in items or []:
            name = getattr(item, "model", None) or getattr(item, "name", None)
            if name is None and isinstance(item, dict):
                name = item.get("model") or item.get("name")
            if name:
                tags.append(str(name))
        return tags

    def close(self) -> None:
        """C23 (2e): release the underlying HTTP pools (the ollama Client exposes a
        public close()) and mark the client unusable; make_llm_client never hands out
        or re-caches a closed client."""
        self.closed = True
        for holder in (self.client, self._probe):
            closer = getattr(holder, "close", None)
            if callable(closer):
                try:
                    closer()
                except Exception:
                    pass

    def describe(self) -> str:
        return f"OllamaClient(model={self.model}, host={self.host}, num_ctx={self.num_ctx})"


class MockClient(LLMClient):
    """Deterministic test double: satisfies the SAME contract (FR-01) without a daemon."""

    def __init__(self, model: str = "mock", scripted: str | None = None):
        self.model = model
        self.scripted = scripted

    def ask_json(self, system_prompt: str, user_prompt: str, max_tokens: int,
                 temperature: float, json_mode: bool = True,
                 json_schema: dict | None = None, think: bool = False) -> AskResult:
        text = self.scripted if self.scripted is not None else '{"ok": true}'
        return AskResult(text=text, tokens_generated=len(text.split()), tokens_per_sec=25.0)

    def health(self) -> bool:
        return True

    def list_models(self) -> list[str]:
        return [self.model]

    def describe(self) -> str:
        return f"MockClient(model={self.model})"


def make_llm_client() -> LLMClient:
    """The factory (FR-01) + C23 (2e) cache: ONE OllamaClient per
    (host, num_ctx, model) instead of two fresh Clients per health poll, /api/models
    and ask. The key is built from the LIVE values at call time, so a Settings change
    (or an OLLAMA_HOST env change) lands as a NEW key - the reload genuinely builds the
    changed configuration while the stale entry is evicted oldest-first and CLOSED.
    C24: num_ctx/host come from the settings registry's EFFECTIVE values (validated,
    corrupt rows fall back) instead of raw app_state reads - the client follows
    exactly what the Settings tab shows, including the FR-05 host precedence."""
    from services import settings_service          # lazy: avoids the import cycle
    model = load_selected_model()
    num_ctx = int(settings_service.get_value("model.num_ctx"))
    host = str(settings_service.get_value("model.ollama_host"))
    key = (host, num_ctx, model)
    with _CLIENT_CACHE_LOCK:
        cached = _CLIENT_CACHE.get(key)
        if cached is not None and not cached.closed:
            return cached
        client = OllamaClient(model=model, host=host, num_ctx=num_ctx)
        silence_noisy_loggers()   # v2: a rebuilt httpx/ollama client must not bring its INFO lines back
        _CLIENT_CACHE[key] = client
        while len(_CLIENT_CACHE) > CLIENT_CACHE_MAX:
            oldest = next(iter(_CLIENT_CACHE))   # insertion order = oldest first
            stale = _CLIENT_CACHE.pop(oldest)
            stale.close()
        return client


def clear_client_cache() -> None:
    """C23: drop and CLOSE every cached client (core tests; a forced rebuild without
    a restart). The next make_llm_client() builds fresh."""
    with _CLIENT_CACHE_LOCK:
        while _CLIENT_CACHE:
            oldest = next(iter(_CLIENT_CACHE))
            stale = _CLIENT_CACHE.pop(oldest)
            stale.close()


def reset_think_cache() -> None:
    """C23: forget every (host, model) think rejection (core tests; e.g. after a
    daemon upgrade that adds thinking support)."""
    with _THINK_LOCK:
        _THINK_UNSUPPORTED.clear()


def _normalize_host(host: str) -> str:
    if "://" in host:
        return host
    return f"http://{host}"


def worker_state() -> str:
    raw = app_state_get(WORKER_STATE_KEY)
    if raw is None:
        return "starting"
    try:
        import json
        return json.loads(raw["value"]).get("state", "starting")
    except (ValueError, KeyError):
        return "starting"


def _model_not_found(error: BaseException) -> bool:
    """C23 (2c): the daemon answers a missing model with HTTP 404 and the ollama
    library carries that status on ResponseError - THE signal. The text heuristic
    ("model" + "not found") stays ONLY as a fallback for libraries without the
    attribute, so a 500 whose message happens to contain the words is never converted."""
    status = getattr(error, "status_code", None)
    if status is not None:
        return status == 404
    text = str(error).lower()
    return "model" in text and ("not found" in text or "no such model" in text)


def _is_schema_rejection(error: BaseException) -> bool:
    """A daemon too old for structured outputs answers 400 for an object `format`."""
    status = getattr(error, "status_code", None)
    text = str(error).lower()
    return status == 400 and ("format" in text or "schema" in text)


def _same_model(listed, wanted) -> bool:
    """/api/ps may report 'lfm3:1.7b', 'LFM3:1.7B' or '...:latest' - compare tolerantly."""
    def norm(value) -> str:
        text = str(value or "").strip().casefold()
        return text[:-len(":latest")] if text.endswith(":latest") else text
    return bool(listed) and norm(listed) == norm(wanted)


def _field(obj, name: str):
    """A field of a dict OR of an ollama pydantic response object (None when absent)."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _seconds(obj, name: str) -> float:
    """An Ollama duration field (nanoseconds) as seconds; 0.0 when absent/garbage."""
    try:
        return float(_field(obj, name) or 0) / 1_000_000_000
    except (TypeError, ValueError):
        return 0.0


def _thinking_of(response: dict) -> str:
    """The reasoning of a finished call: the stream joiner's key, or (a complete,
    non-stream response) the message's own thinking field."""
    if response.get("thinking"):
        return str(response["thinking"])
    message = response.get("message") or {}
    value = message.get("thinking") if hasattr(message, "get") else None
    return str(value or "")


def _is_think_rejection(error: BaseException) -> bool:
    """C23 (2b): STRICT think rejection - the word alone is not enough (a 404 for a
    tag that contains 'think' must never disable anything). Only daemon messages that
    SAY the flag is unsupported/unknown flip the per-(host, model) memory."""
    text = str(error).lower()
    if "think" not in text:
        return False
    return ("not support" in text or "unsupported" in text
            or "unknown" in text or "invalid" in text)


def _is_transport_error(error: BaseException) -> bool:
    """C23 (2d): connection/timeout classes surface raw through the ollama client.
    Matched by class NAME across the MRO - importing httpx here would break the
    no-raw-HTTP security rule (FR-03)."""
    names = {cls.__name__ for cls in type(error).__mro__}
    return bool(names & set(_TRANSPORT_CLASS_NAMES))


def _is_timeout_error(error: BaseException) -> bool:
    """A timeout MIGHT succeed on retry; a refused connection never does (C23 2d)."""
    return "timeout" in type(error).__name__.lower()


def _unreachable_message(host: str) -> str:
    return f"Ollama is not reachable at {host} - start it with: ollama serve"


def _timeout_message(seconds: float) -> str:
    """C33 (D15): the daemon ANSWERED the connection but not the request inside the
    budget - 'not reachable' was a misdiagnosis. The seconds are the client's own
    configured timeout, so the sentence stays true if the budget ever changes."""
    return (f"Ollama did not answer within {int(seconds)}s - the model may still be "
            "loading or the machine is busy")


def validate_lfm3_tag(model: str) -> str:
    import re
    # C29: the pattern now comes from shared.constants - the ONE regex the read guard
    # (core/config._valid_tag) and this write guard share. Behavior unchanged.
    if not isinstance(model, str) or not re.fullmatch(LFM3_TAG_PATTERN, model):
        from core.errors import ModelRejectedError
        raise ModelRejectedError(
            f"only LFM3 models are allowed (names starting with '{LFM3_MODEL_PREFIX}', "
            "letters/digits/dot/dash/colon only)"
        )
    return model
