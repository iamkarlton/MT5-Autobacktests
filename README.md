# MT5 autobacktests

Local file-based pipeline for MetaTrader 5 EA backtesting:

**OHLC optimization → selection → tick validation → WFA → Excel**

One test per MT5 instance (parallel when multiple instances enabled), artifacts under `test_runs/<run_id>/`.

**UI:** FastAPI + React (replaces Streamlit).

## Quick start

```powershell
install.bat
cd frontend && npm install && cd ..
# Copy MT5 portable instance — see mt5_instances/README.md
start.bat
```

- API: http://localhost:8804/api/health (port **8804** — legacy Streamlit uses 8803)  
- React dev UI: http://localhost:5173 (proxies `/api` to 8804)

**Important:** use `start.bat` from this repo root (starts API then waits for health before Vite). Do not run only `npm run dev` without the API.

### Troubleshooting (proxy / API)

| Symptom | Cause | Action |
|---------|-------|--------|
| Vite `ECONNREFUSED 127.0.0.1:8804` | FastAPI not running | Run `start.bat` or `start_api.bat`, keep the API window open |
| `Method Not Allowed` on scan EA | Streamlit on port 8803 | Close legacy `MT5 BACKTESTS 3` dashboard; use API on **8804** |
| API window closes immediately | Python startup error | Read the traceback in the `autobacktests-api` cmd window |
| No `autobacktests-ui` window / no Vite | `start.bat` API wait failed or npm error | Use `start_api.bat` + `start_frontend.bat`; check the `autobacktests-ui` window stays open |
| Red banner in UI | Same as ECONNREFUSED | Start API, refresh http://localhost:5173 |

Verify API: open http://localhost:8804/api/health — must return `{"status":"ok"}` (not an HTML Streamlit page).

CLI:

```powershell
.venv\Scripts\python -m autobacktests run test_runs\<run_id>
```

## Pipeline phases

| Phase | status.json | Output |
|-------|-------------|--------|
| OHLC opti | `ohlc_opti` | `ohlc/passes.json` |
| Selection | `selection` | top % candidates |
| Tick validation | `tick_validation` | `tick/candidate_NN/` |
| WFA | `wfa` | `wfa/candidate_NN/summary.json` |
| Excel | `excel` | `results.xlsx`, `wfa_results.json` |

## Config (`config.json` per test)

Required: `ea`, `symbol`, `timeframe`, `start_date`, `end_date`, `top_pct`, `max_tick_candidates`, `max_wfa_candidates`

Defaults: `top_pct=1` (best 1% OHLC → tick), `wfa_pct=30` (30% tick survivors → WFA).

Optional overrides:

- `wfa_pct`, `mt5_instance_id`, `mt5_timeout_seconds`
- `screening_model`, `validation_model`, `wfa_train_model`
- `baseline_min_trades` (default 1, minimum 1) — mandatory fixed-parameter
  `every_tick_real` gate before any optimization
- `min_tick_survivors` (default 1)
- `fallback_if_empty` (default false) — explicit research-only override that keeps
  the best OHLC passes when filters reject all; fallback candidates are never
  considered valid by default

## Tests

```powershell
.venv\Scripts\python -m pytest tests/ -q
```

427 tests, no real MT5 required (mocked).

## Project layout

```
src/autobacktests/   # runner, pipeline, excel export
src/mt5/             # headless MT5 launcher
src/parsing/         # HTML report parser
src/scoring/         # filters + composite score
src/wfa/             # walk-forward windows + aggregation
config/              # global YAML settings
strategies/          # per-EA configs
test_runs/           # run artifacts (gitignored)
```
