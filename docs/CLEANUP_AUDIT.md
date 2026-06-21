# Audit nettoyage — MT5 autobacktests

Baseline tests: **358 passed** (2026-05-30).

## Keep (workflow fichier)

| Path | Role |
|------|------|
| `src/autobacktests/` | Orchestrateur, pipeline, Excel, params, status |
| `src/mt5/{launcher,ini_generator,set_generator,log_scanner}` | MT5 headless |
| `src/parsing/{html_parser,metric_mapper}` | Rapports HTML |
| `src/scoring/{filters,scorer,ranking}` | Filtres + top % |
| `src/wfa/{window_generator,select_best,wfa_aggregator}` | WFA (fonctions pures) |
| `src/utils/` | Config, exceptions, logger |
| `config/`, `strategies/`, `mt5_instances/` | Config runtime |
| `tests/` | Suite pytest (adaptée au workflow fichier) |

## Removed / deprecated

| Path | Action |
|------|--------|
| `src/mt5/report_locator.py` | Supprimé (stub vide) |
| `src/utils/system_monitor.py` | Supprimé (non utilisé) |
| `src/wfa/wfa_engine.py` | Supprimé (pipeline SQLite legacy) |
| `dashboard/` Streamlit | Remplacé par `frontend/` + API |

## Retained for optional AI (not in core pipeline)

| Path | Role |
|------|------|
| `src/db/`, `src/ai_analysis/`, `src/autobacktests/ai_bridge.py` | Cache analyse IA optionnelle |

## Defaults métier (post-refonte)

- `top_pct`: **1** (meilleur 1 % OHLC → tick)
- `wfa_pct`: **30** (30 % des survivants tick → WFA)
- `max_tick_candidates` / `max_wfa_candidates`: garde-fous volume
