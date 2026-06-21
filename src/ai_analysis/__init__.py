"""AI-powered analysis of backtest + WFA results.

Public entry points:
- analyzer.analyze_group(group_id, *, provider=None, model=None, force=False)
- analyzer.get_cached_analysis(group_id) -> latest row or None

Providers are pluggable (anthropic | openai | openrouter). The choice and
the model name live in `config/global.yaml` under `ai_analysis:`. API keys
are read from a `.env` file at the project root (never committed) — see
.env.example for the variable names.
"""

from __future__ import annotations

from .analyzer import analyze_group, get_cached_analysis
from .config import load_ai_config

__all__ = ["analyze_group", "get_cached_analysis", "load_ai_config"]
