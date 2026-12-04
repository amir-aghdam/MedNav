"""Model providers: which endpoint a model is reached at, and with which credentials.

  compatible   any OpenAI-compatible server you run (vLLM, SGLang, Ollama, LM Studio); needs a base URL
  openai       OpenAI's API                                  (api.openai.com)
  gemini       Google's OpenAI-compatible Gemini endpoint    (generativelanguage.googleapis.com)
  openrouter   OpenRouter, one key for many open and frontier models
  anthropic    Anthropic's Messages API through the official SDK, with structured JSON outputs

API keys are held only by the chat client of one run. ModelConfig hides the key from its repr, so it cannot
reach a log line or an error message through formatting.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field

import anthropic
from jsonschema import Draft202012Validator

from mednav.agent.client import ChatClient, ModelError, OpenAICompatChat, StepResult, profile_for, validate_payload


@dataclass(frozen=True)
class Provider:
    name: str
    label: str
    base_url: str | None          # None: the user supplies one
    needs_key: bool
    max_tokens_field: str = "max_completion_tokens"


PROVIDERS: dict[str, Provider] = {p.name: p for p in (
    Provider("compatible", "Local or open model (vLLM, Ollama, LM Studio)", None, needs_key=False),
    Provider("openai", "OpenAI (GPT)", "https://api.openai.com/v1", needs_key=True),
    Provider("gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", needs_key=True,
             max_tokens_field="max_tokens"),
    Provider("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", needs_key=True),
    Provider("anthropic", "Anthropic (Claude)", None, needs_key=True),
)}


@dataclass(frozen=True)
class ModelConfig:
    provider: str
    model: str
    api_key: str | None = field(default=None, repr=False)
    base_url: str | None = None
    effort: str | None = None
    max_tokens: int = 16000
    temperature: float | None = None
    seed: int | None = None


def make_chat(cfg: ModelConfig) -> ChatClient:
    """A chat client for one run. Raises ValueError for an unknown provider or a missing base URL or key."""
    provider = PROVIDERS.get(cfg.provider)
    if provider is None:
        raise ValueError(f"Unknown provider {cfg.provider!r}; choose one of {', '.join(PROVIDERS)}")
    if not cfg.model.strip():
        raise ValueError("A model name is required.")
    if provider.needs_key and not cfg.api_key:
        raise ValueError(f"{provider.label} needs an API key.")
    if provider.name == "anthropic":
        return AnthropicChat(cfg.model, api_key=cfg.api_key, base_url=cfg.base_url, effort=cfg.effort,
                             max_tokens=cfg.max_tokens)
    base_url = cfg.base_url or provider.base_url
    if not base_url:
        raise ValueError(f"{provider.label} needs a base URL, for example http://localhost:8001/v1")
    return OpenAICompatChat(cfg.model, base_url, profile_for(cfg.model, cfg.effort), api_key=cfg.api_key,
                            max_completion_tokens=cfg.max_tokens, temperature=cfg.temperature, seed=cfg.seed,
                            max_tokens_field=provider.max_tokens_field)


# Models that accept Anthropic's server-side refusal fallback (`fallbacks: "default"`): a request declined by a
# safety classifier is re-run on a fallback model inside the same call instead of failing the note.
_FALLBACK_MODELS = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5")
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicChat:
    """Claude through the Messages API with `output_config.format` (JSON schema), so every answer is valid JSON
    of the step schema. Instructions go in `system`; the rest of the conversation alternates user/assistant."""

    def __init__(self, model: str, api_key: str | None, base_url: str | None = None, effort: str | None = None,
                 max_tokens: int = 16000, retries: int = 5, backoff: float = 2.0, timeout: float = 600.0) -> None:
        self.model, self.effort, self.max_tokens = model, effort, max_tokens
        self.retries, self.backoff = retries, backoff
        # The SDK retries 429/5xx and connection errors itself; our loop adds retries for truncated or invalid
        # answers, so the SDK's own count stays at its default.
        self._client = anthropic.AsyncAnthropic(api_key=api_key, base_url=base_url, timeout=timeout)
        self._validators: dict[int, tuple[dict, Draft202012Validator]] = {}

    async def aclose(self) -> None:
        await self._client.close()

    def _request(self, messages: list[dict], schema: dict) -> dict:
        system = "\n\n".join(m["content"] for m in messages if m["role"] in ("developer", "system"))
        turns = [{"role": m["role"], "content": m["content"]} for m in messages
                 if m["role"] not in ("developer", "system")]
        output_config: dict = {"format": {"type": "json_schema", "schema": schema}}
        if self.effort:
            output_config["effort"] = self.effort
        request = {"model": self.model, "max_tokens": self.max_tokens, "messages": turns,
                   "output_config": output_config}
        if system:
            request["system"] = system
        if self.model in _FALLBACK_MODELS:
            request.update(betas=[_FALLBACK_BETA], fallbacks="default")
        return request

    async def step(self, messages: list[dict], schema: dict) -> StepResult:
        request = self._request(messages, schema)
        last: ModelError | None = None
        for attempt in range(self.retries):
            try:
                result = await self._once(request)
                validate_payload(self._validators, schema, result.payload)
                return result
            except ModelError as exc:
                if not exc.retryable:
                    raise
                last = exc
                await asyncio.sleep(self.backoff * (2 ** attempt))
        assert last is not None
        raise last

    async def _once(self, request: dict) -> StepResult:
        try:
            if "betas" in request:
                response = await self._client.beta.messages.create(**request)
            else:
                response = await self._client.messages.create(**request)
        except anthropic.AuthenticationError as exc:
            raise ModelError("Anthropic rejected the API key.") from exc
        except anthropic.PermissionDeniedError as exc:
            raise ModelError(f"The API key cannot use {self.model}.") from exc
        except anthropic.NotFoundError as exc:
            raise ModelError(f"Unknown Anthropic model {self.model!r}.") from exc
        except anthropic.BadRequestError as exc:
            raise ModelError(f"Anthropic rejected the request: {exc.message[:300]}") from exc
        except anthropic.RateLimitError as exc:
            raise ModelError("Anthropic rate limit reached.", retryable=True) from exc
        except anthropic.APIStatusError as exc:
            raise ModelError(f"Anthropic returned {exc.status_code}.", retryable=exc.status_code >= 500) from exc
        except anthropic.APIConnectionError as exc:
            raise ModelError(f"Could not reach Anthropic: {exc}", retryable=True) from exc
        if response.stop_reason == "refusal":
            category = getattr(response.stop_details, "category", None) if response.stop_details else None
            raise ModelError(f"The model declined this note (category: {category or 'unspecified'}).")
        if response.stop_reason == "max_tokens":
            raise ModelError("The model's answer was cut off.", retryable=True)
        text = next((b.text for b in response.content if b.type == "text"), None)
        if not text:
            raise ModelError("The model returned no answer.")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ModelError(f"The model returned invalid JSON: {exc}") from exc
        return StepResult(payload, response.usage.input_tokens, response.usage.output_tokens)
