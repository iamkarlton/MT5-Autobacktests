"""AI-analysis configuration + .env loading.

Two layers:
- `config/global.yaml` → `ai_analysis:` block (provider, model, max_tokens).
- `.env` file at the repo root → API keys (never read from YAML).

Both are tolerant of missing files: defaults kick in so the rest of the
app keeps working even when no AI provider is configured. The Settings
page is the source of truth for editing `global.yaml`; this module never
writes anywhere.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from utils.config_loader import REPO_ROOT, load_global_config
from utils.exceptions import ConfigError


# --- Defaults --------------------------------------------------------------

# Default models per provider — picked for quality/cost balance circa 2026.
# Easy to override in global.yaml.
_DEFAULT_MODELS: dict[str, str] = {
    "anthropic":  "claude-sonnet-4-5",
    "openai":     "gpt-4o-mini",
    "openrouter": "anthropic/claude-sonnet-4.5",
}

_DEFAULTS: dict[str, Any] = {
    "provider":   "anthropic",
    "model":      None,         # resolved from _DEFAULT_MODELS[provider] if None
    "max_tokens": 2000,
    "temperature": 0.2,
}

_VALID_PROVIDERS = ("anthropic", "openai", "openrouter")


# --- .env loader -----------------------------------------------------------


def _load_dotenv_once() -> None:
    """Load .env from the project root into os.environ. Idempotent."""
    env_path = REPO_ROOT / ".env"
    if not env_path.is_file():
        return
    try:
        from dotenv import load_dotenv
        load_dotenv(env_path, override=False)
    except ImportError:
        # Fallback: parse the file ourselves. Only KEY=VALUE lines, no quoting.
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


# --- Public API ------------------------------------------------------------


def load_ai_config() -> dict[str, Any]:
    """Return the resolved AI config with defaults filled in.

    Shape:
        {
          "provider":    "anthropic" | "openai" | "openrouter",
          "model":       "claude-sonnet-4-5" (or whatever),
          "max_tokens":  2000,
          "temperature": 0.2,
        }
    """
    try:
        global_cfg = load_global_config()
    except ConfigError:
        global_cfg = {}
    raw = global_cfg.get("ai_analysis") if isinstance(global_cfg, dict) else None
    raw = raw if isinstance(raw, dict) else {}

    provider = str(raw.get("provider") or _DEFAULTS["provider"]).lower()
    if provider not in _VALID_PROVIDERS:
        provider = _DEFAULTS["provider"]

    model = raw.get("model") or _DEFAULT_MODELS.get(provider)

    try:
        max_tokens = int(raw.get("max_tokens", _DEFAULTS["max_tokens"]))
        if max_tokens < 1:
            max_tokens = _DEFAULTS["max_tokens"]
    except (TypeError, ValueError):
        max_tokens = _DEFAULTS["max_tokens"]

    try:
        temperature = float(raw.get("temperature", _DEFAULTS["temperature"]))
    except (TypeError, ValueError):
        temperature = _DEFAULTS["temperature"]

    return {
        "provider":    provider,
        "model":       str(model) if model else None,
        "max_tokens":  max_tokens,
        "temperature": temperature,
    }


def get_api_key(provider: str) -> str | None:
    """Read the API key for `provider` from environment / .env.

    Variable names:
        anthropic  → ANTHROPIC_API_KEY
        openai     → OPENAI_API_KEY
        openrouter → OPENROUTER_API_KEY
    """
    _load_dotenv_once()
    env_var = {
        "anthropic":  "ANTHROPIC_API_KEY",
        "openai":     "OPENAI_API_KEY",
        "openrouter": "OPENROUTER_API_KEY",
    }.get(provider.lower())
    if not env_var:
        return None
    val = os.environ.get(env_var, "").strip()
    return val or None


def api_key_status() -> dict[str, bool]:
    """Return {provider: True_if_key_set} for all known providers.

    Convenience for the Settings page indicator. Never leaks the key itself.
    """
    return {p: bool(get_api_key(p)) for p in _VALID_PROVIDERS}


VALID_PROVIDERS = _VALID_PROVIDERS
DEFAULT_MODELS = dict(_DEFAULT_MODELS)
