"""High-level entry point for AI analysis of a group.

Pipeline:
    1. gather_group_data(group_id)          (reporting.report_builder)
    2. build_ai_messages(data)              (reporting.ai_report_prompt)
    3. prompt_hash(system, user, model)     (cache)
    4. find_cached(group_id, hash)          → return early on hit (unless force)
    5. providers.chat(provider, system, user, model=..., max_tokens=...)
    6. insert_analysis(...)                 (cache)
    7. return the final dict

All failures (auth, network, missing key, missing data) are caught and
persisted as rows with `error_message` set, so the UI can show what went
wrong instead of swallowing the exception.
"""

from __future__ import annotations

import logging
from typing import Any, Mapping

from reporting.ai_report_prompt import build_ai_messages
from reporting.report_builder import gather_group_data
from utils.exceptions import ConfigError
from . import cache, providers
from .config import get_api_key, load_ai_config

log = logging.getLogger(__name__)


# --- Cost estimation (rough, USD per 1k tokens) ----------------------------
# These are sticker prices circa late 2025. They're approximate; the Settings
# page shows them as "estimated cost". Models not listed return None.
_PRICING_USD_PER_1K: dict[str, tuple[float, float]] = {
    # (input, output)
    "claude-sonnet-4-5":          (0.003, 0.015),
    "claude-opus-4-5":            (0.015, 0.075),
    "claude-haiku-4-5":           (0.001, 0.005),
    "gpt-4o-mini":                (0.00015, 0.0006),
    "gpt-4o":                     (0.0025, 0.01),
    "anthropic/claude-sonnet-4.5": (0.003, 0.015),
}


def _estimate_cost_usd(
    model: str, input_tokens: int | None, output_tokens: int | None
) -> float | None:
    if input_tokens is None or output_tokens is None:
        return None
    rates = _PRICING_USD_PER_1K.get(model)
    if not rates:
        return None
    inp, out = rates
    return round((input_tokens / 1000.0) * inp + (output_tokens / 1000.0) * out, 5)


# --- Public API ------------------------------------------------------------


def analyze_group(
    group_id: str,
    *,
    provider: str | None = None,
    model: str | None = None,
    max_tokens: int | None = None,
    temperature: float | None = None,
    force: bool = False,
    data: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Run (or fetch the cached) AI analysis for one group.

    Args:
        group_id: the group to analyze (also used as the cache key).
        provider / model / max_tokens / temperature: optional overrides for
            the defaults in `config/global.yaml` → `ai_analysis:`.
        force: skip the cache lookup and always call the LLM.
        data: optional pre-built data dict (matching `gather_group_data`'s
            shape). When supplied, the DB read is bypassed — used by
            `analyze_test_run` to feed file-only data to the same prompt+cache.

    Returns:
        A dict shaped like a cache row:
            {
              "id":             int,
              "group_id":       str,
              "provider":       str,
              "model":          str,
              "response_text":  str (or "" when error_message is set),
              "input_tokens":   int | None,
              "output_tokens":  int | None,
              "cost_usd":       float | None,
              "error_message":  str | None,
              "created_at":     ISO timestamp,
              "from_cache":     bool,   # True iff served without an API call
            }
    """
    if not group_id:
        raise ValueError("analyze_group: group_id is required")

    cfg = load_ai_config()
    provider = (provider or cfg["provider"]).lower()
    model = model or cfg["model"]
    max_tokens = int(max_tokens if max_tokens is not None else cfg["max_tokens"])
    temperature = float(
        temperature if temperature is not None else cfg["temperature"]
    )
    if not model:
        raise ConfigError(
            f"No model configured for provider {provider!r}. Set ai_analysis.model "
            "in config/global.yaml or pass model= explicitly."
        )
    if not get_api_key(provider):
        raise ConfigError(
            f"No API key found for provider {provider!r}. Add the matching "
            "*_API_KEY entry to .env at the repo root."
        )

    if data is None:
        data = gather_group_data(group_id)
    # Sanity: refuse to analyze a group with NO content (saves tokens).
    if (
        not data.get("wfa_cycles")
        and not data.get("candidates")
        and not data.get("results")
    ):
        raise ConfigError(
            f"group {group_id!r} has no results/candidates/wfa data to analyze"
        )

    system, user = build_ai_messages(data)
    h = cache.prompt_hash(system, user, model=model)

    if not force:
        hit = cache.find_cached(group_id, h)
        if hit:
            log.info(
                "AI analysis cache hit for group=%s model=%s (id=%s)",
                group_id, model, hit["id"],
            )
            hit["from_cache"] = True
            return hit

    log.info(
        "calling %s (%s) for group=%s, max_tokens=%d",
        provider, model, group_id, max_tokens,
    )
    try:
        res = providers.chat(
            provider, system, user,
            model=model, max_tokens=max_tokens, temperature=temperature,
        )
    except Exception as e:  # noqa: BLE001  — persist + re-raise
        err = f"{type(e).__name__}: {e}"
        log.error("AI analysis failed for group=%s: %s", group_id, err)
        row_id = cache.insert_analysis({
            "group_id":      group_id,
            "provider":      provider,
            "model":         model,
            "prompt_hash":   h,
            "response_text": "",
            "error_message": err,
        })
        out = cache.latest_for_group(group_id) or {}
        out["id"] = row_id
        out["from_cache"] = False
        return out

    cost = _estimate_cost_usd(model, res.input_tokens, res.output_tokens)
    row_id = cache.insert_analysis({
        "group_id":      group_id,
        "provider":      provider,
        "model":         model,
        "prompt_hash":   h,
        "response_text": res.text,
        "input_tokens":  res.input_tokens,
        "output_tokens": res.output_tokens,
        "cost_usd":      cost,
    })
    log.info(
        "AI analysis persisted id=%s tokens=in:%s/out:%s cost=$%s",
        row_id, res.input_tokens, res.output_tokens, cost,
    )
    row = cache.latest_for_group(group_id) or {}
    row["id"] = row_id
    row["from_cache"] = False
    return row


def get_cached_analysis(group_id: str) -> dict | None:
    """Return the latest cached analysis row for `group_id`, or None."""
    if not group_id:
        return None
    row = cache.latest_for_group(group_id)
    if row:
        row["from_cache"] = True
    return row
