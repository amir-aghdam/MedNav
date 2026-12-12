"""Structured multi-turn chat with an OpenAI-compatible server: a self-hosted one (vLLM, Ollama) or a hosted
API (OpenAI, Gemini, OpenRouter) reached with an API key.

Every step sends the whole conversation and a JSON schema as `response_format` (strict), so a server that
supports structured outputs decodes under a grammar. Every answer is also validated against the schema here,
so a provider that enforces schemas loosely (or not at all) cannot pass an invalid action to the agent. A
provider that rejects the strict schema (for example over an enum-size limit) is asked again without
`strict` for the rest of the run, and the local validation carries the guarantee.
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from jsonschema import Draft202012Validator


class ModelError(RuntimeError):
    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass
class StepResult:
    payload: dict
    input_tokens: int
    output_tokens: int
    reasoning: str | None = None


class ChatClient(Protocol):
    model: str

    async def step(self, messages: list[dict], schema: dict) -> StepResult: ...


@dataclass(frozen=True)
class ModelProfile:
    name: str
    extra_body: dict = field(default_factory=dict)
    system_role: str = "system"      # role of the instructions message; gpt-oss's harmony format uses "developer"


GENERIC = ModelProfile("generic")
# OpenAI's hosted reasoning models (gpt-5 family, o-series): instructions in the developer role, medium effort.
OPENAI_REASONING = ModelProfile("openai-reasoning", {"reasoning_effort": "medium"}, "developer")
_OPENAI_REASONING = re.compile(r"^(openai/)?(gpt-5|o\d)", re.IGNORECASE)

PROFILES = {
    "gpt-oss": ModelProfile("gpt-oss", {"reasoning_effort": "medium"}, "developer"),
    "qwen3": ModelProfile("qwen3", {"chat_template_kwargs": {"enable_thinking": True}}),
    "medgemma": ModelProfile("medgemma", {}),
    # NVIDIA's documented switch for Nemotron 3.5 reasoning; medium effort matches gpt-oss's reasoning_effort.
    "nemotron": ModelProfile("nemotron", {"chat_template_kwargs": {"enable_thinking": True, "medium_effort": True}}),
}


def profile_for(model: str, effort: str | None = None) -> ModelProfile:
    """The model's profile: a tuned one for the families we evaluated, OpenAI's reasoning profile for its hosted
    reasoning models, and otherwise the generic profile (instructions as a system message, no extra keys).
    `effort` sets reasoning_effort where the model takes one (gpt-oss and OpenAI's reasoning models)."""
    name = model.lower()
    profile = next((p for key, p in PROFILES.items() if key.replace("-", "") in name.replace("-", "")), None)
    if profile is None:
        profile = OPENAI_REASONING if _OPENAI_REASONING.match(model) else GENERIC
    if effort is None:
        return profile
    if "reasoning_effort" not in profile.extra_body:
        raise ValueError(f"--effort applies to gpt-oss and OpenAI reasoning models, not {model!r}")
    return ModelProfile(profile.name, {**profile.extra_body, "reasoning_effort": effort}, profile.system_role)


_SCHEMA_REJECTED = re.compile(r"schema|response_format|json_schema|strict", re.IGNORECASE)


class OpenAICompatChat:
    def __init__(self, model: str, base_url: str, profile: ModelProfile, max_completion_tokens: int = 8000,
                 timeout: float = 600.0, temperature: float | None = None, top_p: float | None = None,
                 seed: int | None = None, retries: int = 5, backoff: float = 2.0, api_key: str | None = None,
                 max_tokens_field: str = "max_completion_tokens",
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.model, self.profile = model, profile
        self.max_completion_tokens, self.retries, self.backoff = max_completion_tokens, retries, backoff
        self.max_tokens_field = max_tokens_field
        self.strict = True
        self.sampling = {k: v for k, v in (("temperature", temperature), ("top_p", top_p), ("seed", seed)) if v is not None}
        self._key = api_key
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout, transport=transport,
                                         headers=headers)
        self._validators: dict[int, tuple[dict, Draft202012Validator]] = {}

    async def aclose(self) -> None:
        await self._client.aclose()

    def _body(self, messages: list[dict], schema: dict) -> dict[str, Any]:
        messages = [{**m, "role": self.profile.system_role} if m["role"] in ("developer", "system") else m
                    for m in messages]
        return {
            "model": self.model, "messages": messages, self.max_tokens_field: self.max_completion_tokens,
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "step", "schema": schema, "strict": self.strict}},
            **self.profile.extra_body, **self.sampling,
        }

    async def step(self, messages: list[dict], schema: dict) -> StepResult:
        last: ModelError | None = None
        attempt = 0
        while attempt < self.retries:
            try:
                result = await self._once(self._body(messages, schema))
                validate_payload(self._validators, schema, result.payload)
                return result
            except SchemaRejected:
                # The provider refused the strict schema itself; ask again without strict (not counted as a retry).
                self.strict = False
                continue
            except ModelError as exc:
                if not exc.retryable:
                    raise
                last = exc
                await asyncio.sleep(self.backoff * (2 ** attempt))
                attempt += 1
        assert last is not None
        raise last

    async def _once(self, body: dict) -> StepResult:
        try:
            response = await self._client.post("/chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise ModelError(f"Could not reach the model server: {exc}", retryable=True) from exc
        if response.status_code != 200:
            if (response.status_code == 400 and body["response_format"]["json_schema"]["strict"]
                    and _SCHEMA_REJECTED.search(response.text)):
                raise SchemaRejected(response.text[:300])
            if response.status_code in (401, 403):
                # Provider bodies for auth failures often echo part of the key; say what happened instead.
                raise ModelError(f"The model provider rejected the API key (HTTP {response.status_code}).")
            text = response.text[:300]
            if self._key:
                text = text.replace(self._key, "[key]")
            raise ModelError(f"The model server returned {response.status_code}: {text}",
                             retryable=response.status_code >= 500 or response.status_code == 429)
        data = response.json()
        choice = data["choices"][0]
        if choice.get("finish_reason") == "length":
            # Retried: degenerate repetition under the grammar is a sampling accident, like a server error.
            raise ModelError("The model's answer was cut off.", retryable=True)
        text = choice["message"].get("content")
        if not text:
            raise ModelError("The model returned no answer.")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            # Retried: without a grammar (non-strict providers) malformed JSON is a sampling accident.
            raise ModelError(f"The model returned invalid JSON: {exc}", retryable=not self.strict) from exc
        usage = data.get("usage") or {}
        message = choice["message"]
        return StepResult(payload, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0),
                          message.get("reasoning_content") or message.get("reasoning"))


class SchemaRejected(Exception):
    """The provider rejected the strict response schema (not the answer)."""


def validate_payload(cache: dict[int, tuple[dict, Draft202012Validator]], schema: dict, payload: dict) -> None:
    """Raise a retryable ModelError when an answer does not match the step schema. Validators are cached per
    schema object; the cache keeps the schema alive, so its id cannot be reused by another schema."""
    cached = cache.get(id(schema))
    if cached is None or cached[0] is not schema:
        cached = cache[id(schema)] = (schema, Draft202012Validator(schema))
    validator = cached[1]
    error = next(iter(validator.iter_errors(payload)), None)
    if error is not None:
        raise ModelError(f"The model's answer does not match the action schema: {error.message[:200]}",
                         retryable=True)


class ScriptedChat:
    """Replays prepared payloads in order (tests and offline demos)."""

    model = "scripted"

    def __init__(self, payloads: list[dict]) -> None:
        self._payloads = list(payloads)
        self.calls: list[list[dict]] = []

    async def step(self, messages: list[dict], schema: dict) -> StepResult:
        assert self._payloads, "ScriptedChat has no payload left"
        self.calls.append(list(messages))
        return StepResult(self._payloads.pop(0), 0, 0)
