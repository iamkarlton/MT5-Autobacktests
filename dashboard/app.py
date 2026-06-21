"""Run Test — simple runner UI (1 test at a time, file-only pipeline).

Four sections:
    A. New test form (incl. live parameter editor)
    B. History
    C. Detail view (Cancel / Retry / AI / Excel download)

Dates are displayed in LOCAL time. The runner still persists ISO UTC in
status.json — only the UI converts.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit_autorefresh import st_autorefresh

from _theme import apply_theme
from autobacktests import folder as sr_folder
from autobacktests import params as sr_params
from autobacktests import status as sr_status
from autobacktests.orchestrator import retry_test, spawn_runner
from utils.config_loader import REPO_ROOT, load_yaml
from utils.exceptions import ConfigError


st.set_page_config(page_title="Run Test", layout="wide")
apply_theme()
st.title("Run Test")
st.caption(
    "Lance UN test bout-en-bout (OHLC opti → top % → tick re-test → top N → "
    "WFA → Excel). Aucune écriture en SQLite. Tout reste dans `test_runs/<run_id>/`."
)


# --- Helpers ---------------------------------------------------------------

_TIMEFRAMES = ("M1", "M5", "M15", "M30", "H1", "H4", "D1")

# Curated list of symbols offered out of the box. Any EA can be tested on
# anything in this list (or on a custom symbol via the "Other…" field) — no
# need to edit `universe.symbols` in the strategy YAML.
_COMMON_SYMBOLS: tuple[str, ...] = (
    # Forex majors
    "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "NZDUSD", "USDCAD", "USDCHF",
    # Forex crosses
    "EURJPY", "GBPJPY", "EURGBP", "EURCHF", "AUDJPY", "EURAUD", "GBPCHF",
    # Indices
    "US500", "US30", "NAS100", "DE40", "UK100", "FRA40", "JPN225",
    # Metals
    "XAUUSD", "XAGUSD",
    # Energies
    "USOIL", "UKOIL",
    # Crypto
    "BTCUSD", "ETHUSD",
)
_OTHER_LABEL = "Other…"


def _list_strategies() -> list[str]:
    base = REPO_ROOT / "strategies"
    if not base.is_dir():
        return []
    return sorted(
        p.name for p in base.iterdir()
        if p.is_dir() and (p / "config.yaml").is_file()
    )


def _load_strategy_cfg(ea_id: str) -> dict:
    p = REPO_ROOT / "strategies" / ea_id / "config.yaml"
    try:
        return load_yaml(p)
    except Exception:  # noqa: BLE001
        return {}


def _strategy_defaults(strategy_cfg: dict) -> dict:
    """Reasonable defaults for the form.

    The strategy YAML's `universe` block is a HINT (not a constraint) — we
    pre-fill the form from it when available but you can pick anything else.
    Date range falls back to the last 3 years from today.
    """
    universe = strategy_cfg.get("universe", {})
    today = datetime.now().date()
    yaml_symbols = universe.get("symbols") or []
    yaml_tfs = universe.get("timeframes") or []
    return {
        "symbol":    (yaml_symbols[0] if yaml_symbols else "EURUSD"),
        "timeframe": (yaml_tfs[0] if yaml_tfs else "H1"),
        "start":     (universe.get("date_range") or {}).get("start")
                     or today.replace(year=today.year - 3),
        "end":       (universe.get("date_range") or {}).get("end") or today,
    }


def _validate_form(strategy_cfg: dict, symbol: str, timeframe: str) -> list[str]:
    """Live warnings ONLY for EA-internal symbol whitelists.

    `universe.{symbols,timeframes}` in the YAML is a hint, not a constraint —
    every EA is testable on any symbol/TF by default. We still warn when an
    EA-internal whitelist param (Symboles_Tradables and friends) excludes
    the chosen symbol, since that's a real cause of OnInit failures.
    """
    warnings: list[str] = []
    params = strategy_cfg.get("parameters") or []
    whitelist_keys = ("symboles_tradables", "symbols_to_trade", "symbol_whitelist",
                      "tradable_symbols", "allowed_symbols")
    candidates = []
    if isinstance(params, list):
        candidates = [p for p in params if isinstance(p, dict)]
    elif isinstance(params, dict):
        candidates = [{"name": k, **v} for k, v in params.items() if isinstance(v, dict)]
    for p in candidates:
        name = (p.get("name") or "").lower()
        if name in whitelist_keys:
            value = str(p.get("value", "") or p.get("default", ""))
            wl_symbols = [s.strip().upper() for s in value.split(",") if s.strip()]
            if wl_symbols and symbol.upper() not in wl_symbols:
                warnings.append(
                    f"⚠ Le param EA `{p.get('name')}` = `{value}` ne contient PAS "
                    f"`{symbol}`. MAJ-le dans l'éditeur de params ci-dessous, "
                    "sinon l'EA va refuser l'init."
                )
            break
    return warnings


def _estimate_minutes(max_tick: int, max_wfa: int, max_windows: int = 24) -> int:
    return 25 + max_tick * 5 + max_wfa * max_windows * 30


def _fmt_duration(minutes: int) -> str:
    if minutes < 60:
        return f"~{minutes} min"
    hours = minutes / 60
    if hours < 48:
        return f"~{hours:.1f} h"
    return f"~{hours / 24:.1f} jours"


def _fmt_local(iso_str: str | None) -> str:
    """Convert an ISO timestamp (with TZ) to local time, formatted YYYY-MM-DD HH:MM:SS."""
    if not iso_str:
        return "—"
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return dt.strftime("%Y-%m-%d %H:%M:%S")
        # astimezone() with no arg uses the system local timezone
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return str(iso_str)[:19]


# --- Section A: New test form --------------------------------------------

st.header("New test")

strategies = _list_strategies()
if not strategies:
    st.error("No strategies found under `strategies/`. Create one first.")
    st.stop()

locked, holder_pid = sr_status.is_locked_by_alive_process()
active_folder = sr_status.active_test_folder() if locked else None

if locked:
    if active_folder:
        st.warning(
            f"⚠ A test is already running (pid={holder_pid}). "
            f"Folder: `{active_folder.name}` — see the detail section below."
        )
    else:
        st.warning(f"⚠ A test is running (pid={holder_pid}) but I can't locate its folder.")

# EA picker OUTSIDE the form — selecting an EA must reload the param editor
# below (a form would defer that until submit, which is the wrong UX here).
ea_outside = st.selectbox("EA", strategies, index=0, key="ea_pick")
strategy_cfg = _load_strategy_cfg(ea_outside)
defaults = _strategy_defaults(strategy_cfg)

# --- Parameter editor (also outside the form so type changes propagate) --
st.subheader("Parameters")
st.caption(
    "Coche **optimize** pour qu'un param soit balayé par l'opti génétique "
    "(start/step/stop requis). Sinon il est figé à `value`. Ces réglages "
    "s'appliquent à CE test uniquement — clique **Save back to YAML** pour "
    "en faire les nouveaux défauts de l'EA."
)

# Cache the loaded params per-EA in session_state so user edits survive
# st.dataframe re-runs unless the EA changes.
_ed_key = f"params_editor_{ea_outside}"
if _ed_key not in st.session_state:
    try:
        st.session_state[_ed_key] = sr_params.load_params_for_ea(ea_outside)
    except Exception as e:  # noqa: BLE001
        st.error(f"Could not load params for {ea_outside}: {e}")
        st.session_state[_ed_key] = []

params_list = st.session_state[_ed_key]

if not params_list:
    st.info("No parameters declared in this EA's YAML — nothing to optimize.")
    edited_df = pd.DataFrame()
else:
    df_in = pd.DataFrame(params_list)
    # Ensure the editor shows the right columns in the right order
    for col in ("optimize", "name", "type", "value", "start", "step", "stop"):
        if col not in df_in.columns:
            df_in[col] = None
    df_in = df_in[["optimize", "name", "type", "value", "start", "step", "stop"]]

    edited_df = st.data_editor(
        df_in,
        key=f"params_data_editor_{ea_outside}",
        num_rows="fixed",
        use_container_width=True,
        column_config={
            "optimize": st.column_config.CheckboxColumn(
                "Optimize", default=False, width="small",
            ),
            "name":  st.column_config.TextColumn("Name", disabled=True, width="medium"),
            "type":  st.column_config.SelectboxColumn(
                "Type",
                options=["int", "float", "double", "bool", "string"],
                width="small",
            ),
            "value": st.column_config.TextColumn("Value", width="small"),
            "start": st.column_config.NumberColumn("Start", step=0.001, width="small"),
            "step":  st.column_config.NumberColumn("Step",  step=0.001, width="small"),
            "stop":  st.column_config.NumberColumn("Stop",  step=0.001, width="small"),
        },
    )
    n_opt = int(edited_df["optimize"].fillna(False).astype(bool).sum()) \
        if "optimize" in edited_df.columns else 0
    st.caption(f"**{n_opt} / {len(edited_df)}** params marqués pour optimisation.")

    # Live validation against the edited table
    params_for_validation = edited_df.to_dict("records")
    val_errors = sr_params.validate_params(params_for_validation)
    if val_errors:
        with st.expander(f"⚠ {len(val_errors)} param error(s) — clic pour voir",
                         expanded=False):
            for err in val_errors:
                st.error(err)

    save_cols = st.columns([1, 4])
    with save_cols[0]:
        if st.button("💾 Save back to YAML",
                     help="Écrit ces réglages comme nouveaux défauts de l'EA. "
                          "Affecte les futurs tests qui ne précisent pas leurs propres params."):
            try:
                sr_params.save_params_to_yaml(ea_outside, params_for_validation)
                st.success(f"Params sauvegardés dans strategies/{ea_outside}/config.yaml.")
                # Reset cache so next read picks up the saved version
                st.session_state.pop(_ed_key, None)
            except ConfigError as e:
                st.error(f"Save refusé: {e}")
            except Exception as e:  # noqa: BLE001
                st.error(f"Save failed: {type(e).__name__}: {e}")

# --- The rest of the form (everything but the EA + params editor) --------

with st.form("run_test_form", clear_on_submit=False):
    cols = st.columns(3)
    with cols[0]:
        st.text_input("EA (selected above)", value=ea_outside, disabled=True)
    with cols[1]:
        # Build the symbol options: curated list with the YAML default first
        # (if it's not already in the list), then "Other…" for free text.
        default_sym = defaults.get("symbol", "EURUSD").upper()
        sym_options = list(_COMMON_SYMBOLS)
        if default_sym not in sym_options:
            sym_options.insert(0, default_sym)
        sym_options.append(_OTHER_LABEL)
        symbol_choice = st.selectbox(
            "Symbol",
            sym_options,
            index=sym_options.index(default_sym),
            help="Any symbol can be tested. Pick from the list or 'Other…' for a custom code.",
        )
    with cols[2]:
        # Free-text override — only consumed when 'Other…' is picked above.
        symbol_custom = st.text_input(
            "Symbol (custom)",
            value="" if symbol_choice != _OTHER_LABEL else default_sym,
            disabled=(symbol_choice != _OTHER_LABEL),
            help="Used only when 'Other…' is selected.",
        )
    symbol = symbol_custom.strip() if symbol_choice == _OTHER_LABEL else symbol_choice

    cols = st.columns(3)
    with cols[0]:
        tf_default_idx = (
            _TIMEFRAMES.index(defaults["timeframe"])
            if defaults.get("timeframe") in _TIMEFRAMES
            else _TIMEFRAMES.index("H1")
        )
        timeframe = st.selectbox("Timeframe", _TIMEFRAMES, index=tf_default_idx)
    with cols[1]:
        start_date = st.date_input("Start date", value=defaults.get("start"))
    with cols[2]:
        end_date = st.date_input("End date", value=defaults.get("end"))

    # --- WFA window check (live, against current wfa.yaml) ----------
    from autobacktests.pipeline import check_wfa_window_fits as _check_wfa
    try:
        _wfa_fits, _wfa_info = _check_wfa(str(start_date), str(end_date))
    except Exception:  # noqa: BLE001
        _wfa_fits, _wfa_info = True, {"available_days": 0, "required_days": 0,
                                       "train_days": 0, "test_days": 0,
                                       "shortfall_days": 0}
    _wfa_msg = (
        f"WFA window: needs **{_wfa_info['required_days']} day(s)** "
        f"(train {_wfa_info['train_days']} + test {_wfa_info['test_days']}), "
        f"you have **{_wfa_info['available_days']} day(s)**."
    )
    if _wfa_fits:
        st.caption("✅ " + _wfa_msg)
    else:
        st.error(
            "❌ " + _wfa_msg + f" Add ~{_wfa_info['shortfall_days']} day(s) to "
            "the period, or reduce in_sample/out_of_sample in **Settings → WFA**."
        )

    cols = st.columns(3)
    with cols[0]:
        top_pct = st.slider("Top % (for tick selection)", 1, 50, 10, 1)
    with cols[1]:
        max_tick = st.slider("Max tick candidates", 1, 100, 20, 1)
    with cols[2]:
        max_wfa = st.slider("Max WFA candidates", 1, 20, 5, 1)

    eta_min = _estimate_minutes(max_tick, max_wfa)
    st.caption(
        f"📊 **ETA: {_fmt_duration(eta_min)}** "
        f"(OHLC opti ~25 min + {max_tick} tick × ~5 min + "
        f"{max_wfa} cand × 24 cycles × (train ~25 min + test ~5 min)). "
        "Reduce sliders for faster runs."
    )

    warnings = _validate_form(strategy_cfg, symbol, timeframe)
    for w in warnings:
        st.warning(w)

    submitted = st.form_submit_button(
        "Run test" if not warnings else "Run test (despite warnings)",
        type="primary",
        disabled=locked,
    )

if submitted:
    try:
        # Snapshot the (possibly edited) params for THIS test only
        param_overrides = (
            edited_df.to_dict("records") if not edited_df.empty else None
        )
        if param_overrides:
            errs = sr_params.validate_params(param_overrides)
            if errs:
                raise ConfigError(
                    "Param validation failed (fix the editor above): "
                    + "; ".join(errs)
                )
        cfg = {
            "ea":                   ea_outside,
            "symbol":               symbol.strip(),
            "timeframe":            timeframe,
            "start_date":           str(start_date),
            "end_date":             str(end_date),
            "top_pct":              int(top_pct),
            "max_tick_candidates":  int(max_tick),
            "max_wfa_candidates":   int(max_wfa),
            "param_overrides":      param_overrides,
        }
        folder = sr_folder.new_test_folder(cfg)
        pid = spawn_runner(folder)
        st.success(
            f"Test launched in `{folder.name}` (pid {pid}). "
            "Reload the page or wait — it'll appear in the History below."
        )
    except Exception as e:  # noqa: BLE001
        st.error(f"Could not launch test: {type(e).__name__}: {e}")


# --- Section B: History --------------------------------------------------

st.header("History")
tests = sr_folder.list_tests()
if not tests:
    st.info("No tests yet. Fill the form above and click **Run test**.")
else:
    rows = []
    for t in tests:
        st_dict = sr_status.read_status(t["folder"]) or {}
        rows.append({
            "Run ID":   t["run_id"],
            "EA":       t["config"].get("ea", ""),
            "Sym/TF":   f"{t['config'].get('symbol', '')}/{t['config'].get('timeframe', '')}",
            "Phase":    st_dict.get("phase", "—"),
            "Progress": f"{st_dict.get('progress_pct', 0)}%",
            "Started":  _fmt_local(st_dict.get("started_at") or t["config"].get("created_at")),
            "Finished": _fmt_local(st_dict.get("finished_at")),
            "Error":    (st_dict.get("error") or "")[:80],
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


# --- Section C: Detail ---------------------------------------------------

st.header("Detail")
detail_options = ["(select)"] + [t["run_id"] for t in tests]
selected = st.selectbox("Choose a test", detail_options, index=0)

if selected and selected != "(select)":
    folder = sr_folder.resolve_test_folder(selected)
    st_dict = sr_status.read_status(folder) or {}
    cfg = (sr_folder.read_config(folder) if (folder / "config.json").is_file() else {})

    phase = st_dict.get("phase", "—")
    progress = int(st_dict.get("progress_pct") or 0)

    if phase not in ("done", "failed", "cancelled"):
        st_autorefresh(interval=5_000, key=f"refresh-{selected}")

    icon_map = {"done": "✅", "failed": "❌", "cancelled": "🚫"}
    icon = icon_map.get(phase, "🟡")
    st.subheader(f"{icon} {phase}  ·  {st_dict.get('phase_detail', '')}")
    st.progress(min(progress, 100) / 100.0)

    cols = st.columns(4)
    cols[0].metric("EA", cfg.get("ea", "—"))
    cols[1].metric("Sym/TF", f"{cfg.get('symbol', '—')}/{cfg.get('timeframe', '—')}")
    cols[2].metric("Started", _fmt_local(st_dict.get("started_at")))
    cols[3].metric("Finished", _fmt_local(st_dict.get("finished_at")))

    if st_dict.get("error"):
        from autobacktests.error_diagnosis import (
            has_known_diagnosis as _has_diag,
            parse_mt5_error as _parse_err,
            suggest_fixes as _suggest_fix,
        )

        raw_err = st_dict["error"]
        err_body = raw_err.split(": ", 1)[1] if ": " in raw_err else raw_err
        import re as _re
        mt5_msg = err_body
        scan_path = folder / "ohlc" / "log_scan.json"
        if scan_path.is_file():
            try:
                import json as _json
                scan_data = _json.loads(scan_path.read_text(encoding="utf-8"))
                if scan_data.get("sample_error"):
                    mt5_msg = str(scan_data["sample_error"])
            except (OSError, ValueError):
                pass
        if mt5_msg == err_body:
            m = _re.search(r"MT5 error:\s*(.+?)\.\s*Diagnosis:", err_body)
            if m:
                mt5_msg = m.group(1).strip()
        parsed = _parse_err(mt5_msg)
        fix = _suggest_fix(parsed, cfg)

        st.error(f"**Run failed.** `{raw_err[:400]}`")

        sel_path = folder / "ohlc" / "selection_summary.json"
        if sel_path.is_file() or "OHLC" in err_body or "passes scored" in err_body:
            import json as _json
            sel_data: dict = {}
            if sel_path.is_file():
                try:
                    sel_data = _json.loads(sel_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    sel_data = {}
            if sel_data:
                with st.container(border=True):
                    st.markdown("### OHLC selection / filters")
                    c1, c2, c3 = st.columns(3)
                    c1.metric("Passes scored", sel_data.get("total_passes", "—"))
                    c2.metric("Passed filters", sel_data.get("passed_filters", "—"))
                    c3.metric("Selected for tick", sel_data.get("selected_count", "—"))
                    top_rej = sel_data.get("top_rejection_reasons") or {}
                    if top_rej:
                        st.markdown("**Top filter rejections**")
                        for reason, count in top_rej.items():
                            st.markdown(f"- `{reason}`: {count}")
                    st.caption(
                        "Edit `config/filters.yaml` to relax rules, or set `top_pct: 100` "
                        "and `fallback_if_empty: true` in the test config."
                    )

        with st.container(border=True):
            st.markdown(f"### 🔎 Diagnosis — {fix['title']}")

            # Structured breakdown (only when fields are present)
            if parsed["kind"] == "runtime_error":
                cc = st.columns(4)
                cc[0].metric("Error code", parsed["code"] or "—")
                cc[1].metric("Function",   parsed["function"] or "—")
                cc[2].metric("File",       parsed["file"] or "—")
                cc[3].metric("Line",       parsed["line"] or "—")
                if parsed.get("module"):
                    st.caption(f"Module: `{parsed['module']}`")

            # Likely root causes
            if fix.get("likely"):
                st.markdown("**Causes probables**")
                for cause in fix["likely"]:
                    st.markdown(f"- {cause}")

            # Suggested actions
            if fix.get("actions"):
                st.markdown("**Quoi faire**")
                for action in fix["actions"]:
                    st.markdown(f"- {action}")

            if fix.get("doc_url"):
                st.caption(f"[MT5 docs → runtime error codes]({fix['doc_url']})")

            # Show the raw MT5 message in an expander for reference
            with st.expander("Raw MT5 error", expanded=False):
                st.code(mt5_msg, language="text")

        # MT5 journal preview — last 100 lines of the Tester log on disk
        with st.expander("Last 100 lines of MT5 Tester journal", expanded=False):
            try:
                from utils.config_loader import load_mt5_instances_config
                from mt5.log_scanner import tail_tester_log
                cfg_mt5 = load_mt5_instances_config()
                inst = next(
                    (i for i in (cfg_mt5.get("instances") or [])
                     if isinstance(i, dict) and i.get("enabled")),
                    None,
                )
                if inst:
                    inst_path = Path(inst["path"])
                    if not inst_path.is_absolute():
                        inst_path = REPO_ROOT / inst_path
                    journal = tail_tester_log(inst_path, lines=100)
                    if journal:
                        st.code(journal, language="text")
                    else:
                        st.caption("_No MT5 Tester log found._")
                else:
                    st.caption("_No enabled MT5 instance to read logs from._")
            except Exception as e:  # noqa: BLE001
                st.caption(f"_Could not read MT5 journal: {e}_")

    # --- Action buttons --------------------------------------------------
    btn_cols = st.columns(4)
    is_running = phase not in ("done", "failed", "cancelled", "—")
    is_terminal = phase in ("done", "failed", "cancelled")

    with btn_cols[0]:
        if is_running:
            if st.button("🚫 Cancel", key=f"cancel-{selected}"):
                sr_status.request_cancel(folder)
                st.info(
                    "Cancel requested — the runner will stop at the next phase "
                    "boundary (MT5 can't be interrupted mid-backtest)."
                )
        elif is_terminal:
            if st.button("🔁 Retry (same config)", key=f"retry-{selected}",
                         type="primary"):
                try:
                    new_pid = retry_test(folder)
                    st.success(f"Re-launched as pid {new_pid}. Refresh to follow.")
                except Exception as e:  # noqa: BLE001
                    st.error(f"Retry failed: {e}")

    with btn_cols[1]:
        excel = folder / "results.xlsx"
        if phase == "done" and excel.is_file():
            ai_btn = st.button("🤖 Analyze with AI", key=f"ai-{selected}")
        else:
            ai_btn = False
            st.button("🤖 Analyze with AI", key=f"ai-disabled-{selected}",
                       disabled=True, help="Available once the test is done.")

    with btn_cols[2]:
        if phase == "done" and excel.is_file():
            st.download_button(
                "⬇ results.xlsx",
                data=excel.read_bytes(),
                file_name=f"{selected}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
            )

    with btn_cols[3]:
        st.caption(f"Folder: `{folder.relative_to(REPO_ROOT)}`")

    # --- AI analysis section -----------------------------------------
    if phase == "done":
        from ai_analysis.config import api_key_status as _ai_keys, load_ai_config as _load_ai
        from autobacktests import ai_bridge as _ai_bridge

        ai_cfg = _load_ai()
        prov = ai_cfg["provider"]
        has_key = _ai_keys().get(prov, False)

        cached = _ai_bridge.get_cached_for_test_run(folder)
        if ai_btn:
            if not has_key:
                st.error(
                    f"`{prov.upper()}_API_KEY` missing in `.env` — can't run AI analysis."
                )
            else:
                with st.spinner(f"Calling {prov} / {ai_cfg['model']}…"):
                    try:
                        cached = _ai_bridge.analyze_test_run(folder, force=True)
                    except Exception as e:  # noqa: BLE001
                        st.error(f"AI call failed: {type(e).__name__}: {e}")

        if cached:
            st.markdown("### 🤖 AI insight")
            if cached.get("error_message"):
                st.error(f"Last attempt failed: {cached['error_message']}")
            else:
                meta = []
                if cached.get("input_tokens") is not None:
                    meta.append(f"in: {cached['input_tokens']} tok")
                if cached.get("output_tokens") is not None:
                    meta.append(f"out: {cached['output_tokens']} tok")
                if cached.get("cost_usd") is not None:
                    meta.append(f"≈ ${cached['cost_usd']:.4f}")
                meta.append("cache hit" if cached.get("from_cache") else "fresh")
                st.caption(
                    f"{cached.get('provider')}/{cached.get('model')}  ·  "
                    + "  ·  ".join(meta)
                    + f"  ·  {_fmt_local(cached.get('created_at'))}"
                )
                st.markdown(cached.get("response_text") or "_empty response_")

    # --- Param overrides used (if any) ---------------------------------
    if cfg.get("param_overrides"):
        with st.expander(
            f"Param overrides used for this test ({len(cfg['param_overrides'])} params)",
            expanded=False,
        ):
            st.dataframe(
                pd.DataFrame(cfg["param_overrides"]),
                use_container_width=True, hide_index=True,
            )

    # --- Log tail -------------------------------------------------------
    st.markdown("**Recent log**")
    log_text = sr_status.tail_log(folder, lines=50)
    if log_text:
        st.code(log_text, language="text")
    else:
        st.caption("_log.txt is empty._")
