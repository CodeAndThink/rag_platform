import asyncio
import json
import logging
import math
import random
import time

import httpx


class ModelUnavailable(Exception):
    """A failed model call. `code` is the public error code from API_SPEC."""

    def __init__(self, message: str = "", code: str = "MODEL_UNAVAILABLE", retry_after_seconds: int | None = None):
        super().__init__(message)
        self.code = code
        self.retry_after_seconds = retry_after_seconds


# 404 means a model was withdrawn. It is only worth another try with another model.
RETRYABLE = (404, 429, 498, 500, 502, 503, 504)
STATUS_CODES = {
    400: "UPSTREAM_BAD_RESPONSE", 422: "UPSTREAM_BAD_RESPONSE",
    401: "MODEL_CONFIGURATION_ERROR", 403: "MODEL_CONFIGURATION_ERROR", 404: "MODEL_CONFIGURATION_ERROR",
    413: "MODEL_INPUT_TOO_LARGE", 429: "RATE_LIMITED", 498: "MODEL_CAPACITY_EXCEEDED",
    500: "MODEL_UNAVAILABLE", 502: "MODEL_UNAVAILABLE", 503: "MODEL_UNAVAILABLE", 504: "UPSTREAM_TIMEOUT",
}


def broken_output(response: httpx.Response) -> bool:
    """The model wrote invalid JSON. Unlike other 400 errors, another try can succeed."""
    try:
        return response.status_code == 400 and response.json()["error"]["code"] == "json_validate_failed"
    except (ValueError, KeyError, TypeError):
        return False


def status_error(response: httpx.Response) -> ModelUnavailable:
    status = response.status_code
    retry_after = response.headers.get("Retry-After", "")
    logging.getLogger(__name__).warning("Groq request failed upstream_status=%s", status)
    return ModelUnavailable(f"Groq HTTP {status}", STATUS_CODES.get(status, "UPSTREAM_ERROR"),
                            int(retry_after) if retry_after.isdigit() else None)


class Models:
    """The models one call may use, in order. Shared state skips models that are out of quota or gone."""

    def __init__(self, blocked: dict[str, tuple[float, str]], alias: str, model: dict, options: dict):
        self.blocked, self.alias, self.options = blocked, alias, options
        names = [model["id"], *model.get("fallback_models", [])]
        now = time.monotonic()
        self.queue = [name for name in names if blocked.get(name, (0, ""))[0] <= now]
        self.failures = 0
        # For a call with a short time limit, waiting for the same model would use up the limit.
        self.tries = 1 if model.get("switch_at_once") else 2
        if not self.queue:
            until, code = min(blocked[name] for name in names)
            raise ModelUnavailable("No model is available", code,
                                   max(1, math.ceil(until - now)) if code == "RATE_LIMITED" else None)

    @property
    def current(self) -> str:
        return self.queue[0]

    @property
    def request(self) -> dict:
        """The model with its own settings, which win over the settings of the alias."""
        return {"model": self.current, **self.options.get("model_options", {}).get(self.current, {})}

    def after_failure(self, failure: ModelUnavailable, status: int | None, delay: float) -> float | None:
        """Return the seconds to wait before the next try, or None to give up."""
        wait = failure.retry_after_seconds or 0
        self.failures += 1
        if status == 404:
            self.block(self.options["missing_model_seconds"], failure.code)
        elif status == 429 and wait > self.options["max_wait_seconds"]:
            self.block(wait, failure.code)
        elif self.failures < self.tries or len(self.queue) == 1:
            return max(delay, wait)
        if len(self.queue) == 1:
            return None
        logging.getLogger(__name__).warning("llm alias=%s leaves model=%s code=%s", self.alias, self.current,
                                            failure.code)
        self.queue.pop(0)
        self.failures = 0
        return 0

    def block(self, seconds: float, code: str) -> None:
        self.blocked[self.current] = (time.monotonic() + seconds, code)


class GroqClient:
    def __init__(self, api_key: str, config: dict):
        self.config = config
        self.api_key = api_key
        self.blocked: dict[str, tuple[float, str]] = {}

    async def stream_complete(self, alias: str, messages: list[dict]):
        if not self.api_key:
            raise ModelUnavailable("Chưa cấu hình Groq", "MODEL_CONFIGURATION_ERROR")
        model, options = self.config["models"][alias], self.config["groq"]
        payload = {"messages": messages, "temperature": model["temperature"],
                   "max_completion_tokens": model["max_output_tokens"], "stream": True}
        if model.get("stream_reasoning_effort"):
            payload.update(reasoning_effort=model["stream_reasoning_effort"], include_reasoning=False)
        delivered = False
        models = Models(self.blocked, alias, model, options)
        failure = ModelUnavailable("Groq stream unavailable", "UPSTREAM_TIMEOUT")
        async with httpx.AsyncClient(timeout=options["timeout_seconds"]) as client:
            for attempt in range(min(options["max_retries"], 3) + 1):
                delay, status = 2 ** attempt + random.random(), None
                try:
                    async with client.stream("POST", options["base_url"] + "/chat/completions",
                                             headers={"Authorization": f"Bearer {self.api_key}"}, json={**payload, **models.request}) as response:
                        if response.status_code != 200:
                            failure, status = status_error(response), response.status_code
                            if status not in RETRYABLE:
                                raise failure
                        else:
                            async for line in response.aiter_lines():
                                if not line.startswith("data:"):
                                    continue
                                data = line[5:].strip()
                                if data == "[DONE]":
                                    return
                                body = json.loads(data)
                                choices = body.get("choices") or []
                                content = (choices[0].get("delta") or {}).get("content") if choices else None
                                if content:
                                    delivered = True
                                    yield content
                            raise httpx.ReadError("Stream ended before completion")
                except httpx.TransportError as exc:
                    failure = ModelUnavailable("Luồng mô hình bị gián đoạn", "UPSTREAM_TIMEOUT")
                    if delivered:
                        raise failure from exc
                except (ValueError, KeyError, TypeError, IndexError) as exc:
                    raise ModelUnavailable("Phản hồi mô hình không hợp lệ", "UPSTREAM_BAD_RESPONSE") from exc
                delay = models.after_failure(failure, status, delay)
                if attempt >= min(options["max_retries"], 3) or delay is None:
                    break
                await asyncio.sleep(delay)
        raise failure

    async def complete(self, alias: str, messages: list[dict], *, json_mode: bool = True,
                       reasoning_effort: str | None = None) -> str:
        if not self.api_key:
            raise ModelUnavailable("Chưa cấu hình Groq", "MODEL_CONFIGURATION_ERROR")
        model = self.config["models"][alias]
        options = self.config["groq"]
        reasoning_effort = reasoning_effort or model.get("reasoning_effort")
        payload = {
            "messages": messages,
            "temperature": model["temperature"],
            "max_completion_tokens": model["max_output_tokens"],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if reasoning_effort is not None:
            payload["reasoning_effort"] = reasoning_effort
            payload["include_reasoning"] = False
        retries = min(options["max_retries"], 3)
        models = Models(self.blocked, alias, model, options)
        failure = ModelUnavailable("Groq unavailable", "UPSTREAM_TIMEOUT")
        started = time.perf_counter()
        async with httpx.AsyncClient(timeout=options["timeout_seconds"]) as client:
            for attempt in range(retries + 1):
                delay, status = 2 ** attempt + random.random(), None
                try:
                    response = await client.post(
                        options["base_url"] + "/chat/completions",
                        headers={"Authorization": f"Bearer {self.api_key}"},
                        json={**payload, **models.request},
                    )
                    if response.status_code == 200:
                        body = response.json()
                        usage = body.get("usage") or {}
                        logging.getLogger(__name__).info(
                            "llm alias=%s model=%s seconds=%.3f retries=%d input_tokens=%s output_tokens=%s",
                            alias, models.current, time.perf_counter() - started, attempt,
                            usage.get("prompt_tokens"), usage.get("completion_tokens"),
                        )
                        return body["choices"][0]["message"]["content"]
                    failure, status = status_error(response), response.status_code
                    if status not in RETRYABLE and not broken_output(response):
                        raise failure
                except httpx.TransportError:
                    failure = ModelUnavailable("Groq transport error", "UPSTREAM_TIMEOUT")
                except (KeyError, IndexError, ValueError, TypeError) as exc:
                    raise ModelUnavailable("Phản hồi mô hình không hợp lệ", "UPSTREAM_BAD_RESPONSE") from exc
                delay = models.after_failure(failure, status, delay)
                if attempt >= retries or delay is None:
                    break
                await asyncio.sleep(delay)
        raise failure
