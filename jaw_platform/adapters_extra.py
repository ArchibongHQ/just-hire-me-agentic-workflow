"""Extra LLM provider adapters (row 72).

The base adapters cover Anthropic, OpenAI, Google, OpenRouter and
Ollama. These add the OpenAI-compatible providers users most often
ask for, on the same guards: keys only from the environment, model
only from the task-to-model mapping, no live call unless the caller
allows it or injects a transport. Register with register_adapters()
so routing validation and provider status see them too.
"""
from __future__ import annotations

from .llm import ADAPTERS, OpenAIAdapter


class DeepSeekAdapter(OpenAIAdapter):
    provider = "deepseek"
    endpoint = "https://api.deepseek.com/chat/completions"
    env_keys = ("DEEPSEEK_API_KEY",)


class MistralAdapter(OpenAIAdapter):
    provider = "mistral"
    endpoint = "https://api.mistral.ai/v1/chat/completions"
    env_keys = ("MISTRAL_API_KEY",)


class GroqAdapter(OpenAIAdapter):
    provider = "groq"
    endpoint = "https://api.groq.com/openai/v1/chat/completions"
    env_keys = ("GROQ_API_KEY",)


class TogetherAdapter(OpenAIAdapter):
    provider = "together"
    endpoint = "https://api.together.xyz/v1/chat/completions"
    env_keys = ("TOGETHER_API_KEY",)


class XAIAdapter(OpenAIAdapter):
    provider = "xai"
    endpoint = "https://api.x.ai/v1/chat/completions"
    env_keys = ("XAI_API_KEY",)


EXTRA_ADAPTERS = {cls.provider: cls for cls in (
    DeepSeekAdapter, MistralAdapter, GroqAdapter, TogetherAdapter,
    XAIAdapter)}


def register_adapters():
    """Add the extra providers to the shared registry. Idempotent."""
    ADAPTERS.update(EXTRA_ADAPTERS)
    return sorted(EXTRA_ADAPTERS)
