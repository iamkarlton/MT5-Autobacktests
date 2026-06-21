"""Pluggable LLM providers (Anthropic / OpenAI / OpenRouter).

Each provider exposes the same `chat(system, user, *, model, max_tokens,
temperature) -> ChatResult` contract. The analyzer doesn't care which one
is wired in — it just hands it text and reads back text + token counts.

Lazy imports: the SDKs are imported only inside the matching provider's
chat() call. A user with only an Anthropic key installed shouldn't be
forced to install openai too.

OpenRouter is OpenAI-API-compatible, so it reuses the openai SDK with a
different base_url. Same code path, different transport.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from utils.exceptions import ConfigError
from .config import get_api_key


@dataclass(frozen=True)
class ChatResult:
    text:          str
    input_tokens:  int | None = None
    output_tokens: int | None = None
    raw:           Any = None     # provider-specific raw response (debug only)


# --- Anthropic --------------------------------------------------------------


def _chat_anthropic(
    system: str,
    user: str,
    *,
    model: str,
    max_tokens: int,
    temperature: float,
) -> ChatResult:
    key = get_api_key("anthropic")
    if not key:
        raise ConfigError(
            "Anthropic API key not set. Add ANTHROPIC_API_KEY to .env."
        )
    try:
        import anthropic
    except ImportError as e:  # pragma: no cover
        raise ConfigError(
            "anthropic SDK not installed. Run `pip install anthropic`."
        ) from e

    client = anthropic.Anthropic(api_key=key)
    resp = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        temperature=temperature,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    text = "".join(
        block.text for block in resp.content if getattr(block, "type", "") == "text"
    )
    usage = getattr(resp, "usage", None)
    return ChatResult(
        text=text,
        input_tokens=getattr(usage, "input_tokens", None) if usage else None,
        output_tokens=getattr(usage, "output_tokens", None) if usage else None,
        raw=resp,
    )


# --- OpenAI -----------------------------------------------------------------


def _chat_openai(
    system: str,
    user: str,
    *,
    model: str,
    max_tokens: int,
    temperature: float,
    base_url: str | None = None,
    api_key_provider: str = "openai",
) -> ChatResult:
    key = get_api_key(api_key_provider)
    if not key:
        raise ConfigError(
            f"{api_key_provider.title()} API key not set. "
            f"Add {api_key_provider.upper()}_API_KEY to .env."
        )
    try:
        from openai import OpenAI
    except ImportError as e:  # pragma: no cover
        raise ConfigError(
            "openai SDK not installed. Run `pip install openai`."
        ) from e

    client = OpenAI(api_key=key, base_url=base_url) if base_url else OpenAI(api_key=key)
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
        max_tokens=max_tokens,
        temperature=temperature,
    )
    choice = resp.choices[0]
    text = choice.message.content or ""
    usage = getattr(resp, "usage", None)
    return ChatResult(
        text=text,
        input_tokens=getattr(usage, "prompt_tokens", None) if usage else None,
        output_tokens=getattr(usage, "completion_tokens", None) if usage else None,
        raw=resp,
    )


# --- OpenRouter (OpenAI-compatible) -----------------------------------------


def _chat_openrouter(
    system: str,
    user: str,
    *,
    model: str,
    max_tokens: int,
    temperature: float,
) -> ChatResult:
    return _chat_openai(
        system, user,
        model=model, max_tokens=max_tokens, temperature=temperature,
        base_url="https://openrouter.ai/api/v1",
        api_key_provider="openrouter",
    )


# --- Dispatcher -------------------------------------------------------------


_PROVIDERS = {
    "anthropic":  _chat_anthropic,
    "openai":     _chat_openai,
    "openrouter": _chat_openrouter,
}


def chat(
    provider: str,
    system: str,
    user: str,
    *,
    model: str,
    max_tokens: int = 2000,
    temperature: float = 0.2,
) -> ChatResult:
    """Send a 2-message chat (system + user) and return the response text + usage.

    Raises:
        ConfigError: unknown provider, missing SDK, or missing API key.
        Any exception the underlying SDK raises (network, auth, rate-limit).
    """
    handler = _PROVIDERS.get(provider.lower())
    if handler is None:
        raise ConfigError(
            f"Unknown AI provider: {provider!r}. "
            f"Expected one of {sorted(_PROVIDERS)}"
        )
    return handler(
        system, user,
        model=model, max_tokens=max_tokens, temperature=temperature,
    )
