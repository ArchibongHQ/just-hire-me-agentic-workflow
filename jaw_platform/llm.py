"""LLM client interface and provider adapters (stubs by default).

Rules enforced here:
- No bundled keys. Keys come only from environment variables the user
  sets on their own machine; they are never stored in config files,
  logged, or returned.
- No hardcoded model IDs. The model always comes from the caller's
  task-to-model mapping (see routing.py) or an explicit argument.
- No live call unless the caller passes ``allow_live=True`` or injects a
  ``transport`` callable. Tests inject fake transports; the default
  ``complete()`` refuses, so importing this module can never spend money.
- The agent-driven default needs no adapter at all: whichever coding or
  personal agent runs the workflow does the writing itself.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field


class LLMError(Exception):
    """Plain, final-for-this-run LLM error."""


class LLMNotConfigured(LLMError):
    pass


@dataclass
class LLMRequest:
    task: str
    prompt: str
    model: str = ""                 # from task-to-model mapping, required
    system: str = ""
    max_tokens: int = 2048
    temperature: float = 0.4


@dataclass
class LLMResponse:
    text: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    raw: dict = field(default_factory=dict, repr=False)


class BaseAdapter:
    """One provider. Subclasses define endpoint, env keys, wire format."""

    provider = "base"
    endpoint = ""
    env_keys: tuple = ()            # first set wins
    key_required = True

    def __init__(self, env=None, base_url=None):
        self._env = os.environ if env is None else env
        self.base_url = base_url or self.endpoint

    # -- configuration -------------------------------------------------
    def api_key(self):
        for name in self.env_keys:
            value = self._env.get(name)
            if value:
                return value
        return None

    def is_configured(self):
        return (not self.key_required) or bool(self.api_key())

    def status(self):
        """Safe to display: names the env var, never the value."""
        return {"provider": self.provider, "configured": self.is_configured(),
                "env_keys": list(self.env_keys),
                "key_required": self.key_required,
                "endpoint": self.base_url}

    # -- wire format (pure; unit-testable without network) -------------
    def build_headers(self):
        raise NotImplementedError

    def build_payload(self, request: LLMRequest) -> dict:
        raise NotImplementedError

    def parse_response(self, payload: dict, request: LLMRequest) -> LLMResponse:
        raise NotImplementedError

    # -- completion ------------------------------------------------------
    def complete(self, request: LLMRequest, transport=None,
                 allow_live=False) -> LLMResponse:
        if not request.model:
            raise LLMNotConfigured(
                "no model set: configure the task-to-model mapping; "
                "model IDs are never hardcoded")
        if self.key_required and not self.api_key():
            raise LLMNotConfigured(
                f"{self.provider} key not set; set one of "
                f"{', '.join(self.env_keys)} in the environment")
        headers = self.build_headers()
        body = self.build_payload(request)
        if transport is not None:
            payload = transport(self.base_url, headers, body)
        elif allow_live:
            payload = _urllib_transport(self.base_url, headers, body)
        else:
            raise LLMError(
                "live LLM calls are off by default; pass allow_live=True "
                "or inject a transport")
        if isinstance(payload, (str, bytes)):
            payload = json.loads(payload)
        return self.parse_response(payload, request)


def _urllib_transport(url, headers, body):
    import urllib.request
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


class AnthropicAdapter(BaseAdapter):
    provider = "anthropic"
    endpoint = "https://api.anthropic.com/v1/messages"
    env_keys = ("ANTHROPIC_API_KEY",)

    def build_headers(self):
        return {"x-api-key": self.api_key() or "",
                "anthropic-version": "2023-06-01"}

    def build_payload(self, request):
        body = {"model": request.model, "max_tokens": request.max_tokens,
                "temperature": request.temperature,
                "messages": [{"role": "user", "content": request.prompt}]}
        if request.system:
            body["system"] = request.system
        return body

    def parse_response(self, payload, request):
        text = "".join(b.get("text", "") for b in payload.get("content", [])
                       if isinstance(b, dict) and b.get("type") == "text")
        usage = payload.get("usage") or {}
        return LLMResponse(text, self.provider,
                           payload.get("model") or request.model,
                           int(usage.get("input_tokens") or 0),
                           int(usage.get("output_tokens") or 0), payload)


class OpenAIAdapter(BaseAdapter):
    provider = "openai"
    endpoint = "https://api.openai.com/v1/chat/completions"
    env_keys = ("OPENAI_API_KEY",)

    def build_headers(self):
        return {"Authorization": f"Bearer {self.api_key() or ''}"}

    def build_payload(self, request):
        messages = ([{"role": "system", "content": request.system}]
                    if request.system else [])
        messages.append({"role": "user", "content": request.prompt})
        return {"model": request.model, "messages": messages,
                "max_tokens": request.max_tokens,
                "temperature": request.temperature}

    def parse_response(self, payload, request):
        choices = payload.get("choices") or [{}]
        text = ((choices[0].get("message") or {}).get("content") or "")
        usage = payload.get("usage") or {}
        return LLMResponse(text, self.provider,
                           payload.get("model") or request.model,
                           int(usage.get("prompt_tokens") or 0),
                           int(usage.get("completion_tokens") or 0), payload)


class GoogleAdapter(BaseAdapter):
    provider = "google"
    endpoint = ("https://generativelanguage.googleapis.com/v1beta/models/"
                "{model}:generateContent")
    env_keys = ("GEMINI_API_KEY", "GOOGLE_API_KEY")

    def build_headers(self):
        return {"x-goog-api-key": self.api_key() or ""}

    def url_for(self, request):
        return self.base_url.format(model=request.model)

    def build_payload(self, request):
        body = {"contents": [{"parts": [{"text": request.prompt}]}],
                "generationConfig": {"maxOutputTokens": request.max_tokens,
                                     "temperature": request.temperature}}
        if request.system:
            body["systemInstruction"] = {"parts": [{"text": request.system}]}
        return body

    def complete(self, request, transport=None, allow_live=False):
        # Endpoint embeds the model; route through the same guards.
        original = self.base_url
        try:
            if request.model:
                self.base_url = self.url_for(request)
            return super().complete(request, transport, allow_live)
        finally:
            self.base_url = original

    def parse_response(self, payload, request):
        candidates = payload.get("candidates") or [{}]
        parts = ((candidates[0].get("content") or {}).get("parts") or [])
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        usage = payload.get("usageMetadata") or {}
        return LLMResponse(text, self.provider, request.model,
                           int(usage.get("promptTokenCount") or 0),
                           int(usage.get("candidatesTokenCount") or 0),
                           payload)


class OpenRouterAdapter(OpenAIAdapter):
    provider = "openrouter"
    endpoint = "https://openrouter.ai/api/v1/chat/completions"
    env_keys = ("OPENROUTER_API_KEY",)


class OllamaAdapter(BaseAdapter):
    """Local models via a user-run Ollama server. No key, no cloud."""
    provider = "ollama"
    endpoint = "http://127.0.0.1:11434/api/chat"
    env_keys = ("OLLAMA_HOST",)
    key_required = False

    def __init__(self, env=None, base_url=None):
        super().__init__(env=env, base_url=base_url)
        host = (self._env.get("OLLAMA_HOST") or "").strip()
        if host and not base_url:
            self.base_url = host.rstrip("/") + "/api/chat"

    def build_headers(self):
        return {}

    def build_payload(self, request):
        messages = ([{"role": "system", "content": request.system}]
                    if request.system else [])
        messages.append({"role": "user", "content": request.prompt})
        return {"model": request.model, "messages": messages,
                "stream": False,
                "options": {"temperature": request.temperature,
                            "num_predict": request.max_tokens}}

    def parse_response(self, payload, request):
        text = ((payload.get("message") or {}).get("content") or "")
        return LLMResponse(text, self.provider,
                           payload.get("model") or request.model,
                           int(payload.get("prompt_eval_count") or 0),
                           int(payload.get("eval_count") or 0), payload)


ADAPTERS = {cls.provider: cls for cls in
            (AnthropicAdapter, OpenAIAdapter, GoogleAdapter,
             OpenRouterAdapter, OllamaAdapter)}


def _register_extra_adapters():
    # Lazy: adapters_extra imports this module.
    from .adapters_extra import register_adapters
    return register_adapters()


def get_adapter(provider, env=None, base_url=None):
    _register_extra_adapters()
    cls = ADAPTERS.get(str(provider or "").strip().lower())
    if cls is None:
        raise LLMNotConfigured(
            f"unknown provider '{provider}'; choose one of "
            + ", ".join(sorted(ADAPTERS)))
    return cls(env=env, base_url=base_url)


def provider_statuses(env=None):
    """Readiness rows for every provider (no key values, ever)."""
    _register_extra_adapters()
    return [cls(env=env).status() for cls in ADAPTERS.values()]
