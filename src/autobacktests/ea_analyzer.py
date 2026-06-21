"""EA parameter catalog analyzer with diagnostics for dashboard import."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from autobacktests import ea_import
from autobacktests.params import enrich_params_with_suggested_ranges
from utils.config_loader import REPO_ROOT

_INPUT_LINE_RE = re.compile(
    r"^\s*(?:sinput|input)\s+"
    r"(?!group\b)"
    r"(?P<type>\w+)\s+"
    r"(?P<name>\w+)"
    r"(?:\s*=\s*(?P<value>[^;]+))?"
    r"\s*;",
    re.IGNORECASE,
)
_GROUP_RE = re.compile(
    r'^\s*(?:sinput|input)\s+group\s+"([^"]+)"',
    re.IGNORECASE,
)
_INCLUDE_RE = re.compile(
    r'^\s*#include\s+[<"]([^>"]+)[>"]',
    re.MULTILINE,
)

_CATALOG_VERSION = 1


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _file_hash(path: Path | None) -> str | None:
    if path is None or not path.is_file():
        return None
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()[:16]


def _resolve_includes(
    mq5_path: Path,
    root_text: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (resolved includes, missing includes)."""
    resolved: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    seen: set[str] = {str(mq5_path.resolve())}

    def _walk(text: str, parent: Path) -> None:
        roots = ea_import._mq5_include_roots(parent)
        for m in _INCLUDE_RE.finditer(text):
            rel = m.group(1).replace("\\", "/")
            found = False
            for base in roots:
                inc_path = (base / Path(rel)).resolve()
                key = str(inc_path)
                if inc_path.is_file() and key not in seen:
                    seen.add(key)
                    resolved.append({
                        "path": str(inc_path),
                        "relative": rel,
                        "from": str(parent),
                    })
                    inc_text = ea_import._read_text_auto_encoding(inc_path)
                    _walk(inc_text, inc_path)
                    found = True
                    break
            if not found:
                missing.append({"relative": rel, "from": str(parent)})

    _walk(root_text, mq5_path)
    return resolved, missing


def _scan_inputs_with_meta(
    text: str,
    *,
    source_file: str,
    enums: dict[str, list[dict[str, str]]],
) -> list[dict[str, Any]]:
    """Parse inputs with line, group, and source metadata."""
    rows: list[dict[str, Any]] = []
    current_group: str | None = None
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.split("//", 1)[0].strip()
        if not line:
            continue
        gm = _GROUP_RE.match(line)
        if gm:
            current_group = gm.group(1)
            continue
        m = _INPUT_LINE_RE.match(line)
        if not m:
            continue
        raw_type = m.group("type")
        name = m.group("name")
        value_raw = (m.group("value") or "").strip()
        type_lower = raw_type.lower()
        unsupported = type_lower not in ea_import._MQ5_BUILTIN_TYPES and raw_type not in enums
        rows.append({
            "name": name,
            "type_mql5": raw_type,
            "type_ui": "enum" if raw_type in enums else ea_import._mq5_type_to_param_type(type_lower),
            "default_raw": value_raw or None,
            "input_group": current_group,
            "line": line_no,
            "source_file": source_file,
            "is_sinput": line.lstrip().lower().startswith("sinput"),
            "unsupported_type": unsupported,
        })
    return rows


def _dedupe_inputs(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Keep first occurrence; main file wins over includes via caller order."""
    out: list[dict[str, Any]] = []
    duplicates: list[str] = []
    seen: set[str] = set()
    for row in rows:
        name = row["name"]
        if name in seen:
            duplicates.append(name)
            continue
        seen.add(name)
        out.append(row)
    return out, duplicates


def _compute_confidence(diagnostics: list[dict[str, Any]]) -> str:
    codes = {d["code"] for d in diagnostics}
    if codes & {"missing_mq5", "mq5_empty", "parse_error"}:
        return "error"
    if codes & {"include_missing", "duplicate_input", "unsupported_type", "bool_saved_as_float"}:
        return "warning"
    if codes:
        return "warning"
    return "ok"


def analyze_mq5_path(mq5_path: Path) -> dict[str, Any]:
    """Build catalog fragment from a single .mq5 file."""
    text = ea_import._read_text_auto_encoding(mq5_path)
    bundle = ea_import._mq5_source_bundle(mq5_path, text)
    enums = ea_import.parse_mq5_enums(bundle)
    includes_resolved, includes_missing = _resolve_includes(mq5_path, text)

    # Scan main file first, then includes in resolution order
    all_rows: list[dict[str, Any]] = []
    all_rows.extend(_scan_inputs_with_meta(text, source_file=str(mq5_path), enums=enums))
    for inc in includes_resolved:
        inc_path = Path(inc["path"])
        inc_text = ea_import._read_text_auto_encoding(inc_path)
        all_rows.extend(
            _scan_inputs_with_meta(inc_text, source_file=str(inc_path), enums=enums)
        )

    inputs_meta, duplicates = _dedupe_inputs(all_rows)
    params = enrich_params_with_suggested_ranges(
        ea_import._parse_mq5_inputs_from_text(bundle, enums)
    )

    diagnostics: list[dict[str, Any]] = []
    if not params:
        diagnostics.append({
            "code": "mq5_empty",
            "level": "error",
            "message": ".mq5 trouvé mais aucun input parsable",
        })
    for inc in includes_missing:
        diagnostics.append({
            "code": "include_missing",
            "level": "warning",
            "message": f"Include introuvable : {inc['relative']}",
            "detail": inc,
        })
    for name in duplicates:
        diagnostics.append({
            "code": "duplicate_input",
            "level": "warning",
            "message": f"Input dupliqué ignoré : {name}",
        })
    for row in inputs_meta:
        if row.get("unsupported_type"):
            diagnostics.append({
                "code": "unsupported_type",
                "level": "warning",
                "message": f"Type MQL5 non standard : {row['name']} ({row['type_mql5']})",
            })

    return {
        "mq5_path": str(mq5_path),
        "mq5_hash": _file_hash(mq5_path),
        "parser_mode": "tokenizer+regex",
        "includes_resolved": includes_resolved,
        "includes_missing": includes_missing,
        "inputs_meta": inputs_meta,
        "enums": {k: v for k, v in enums.items() if k not in ea_import._MQ5_BUILTIN_ENUM_OPTIONS},
        "enum_count": len(enums),
        "parameters": params,
        "param_count": len(params),
        "diagnostics": diagnostics,
        "confidence": _compute_confidence(diagnostics),
    }


def analyze_ex5(
    ex5_path: Path,
    folder_root: Path,
    *,
    strategy_id: str | None = None,
    recursive: bool = True,
) -> dict[str, Any]:
    """Full EA analysis: discovery, mq5 parse, set overlay, diagnostics."""
    sid = strategy_id or ea_import.strategy_id_from_ex5(ex5_path, folder_root)
    set_path, mq5_path, source = ea_import.resolve_mq5_for_ex5(
        ex5_path, folder_root, recursive=recursive
    )

    diagnostics: list[dict[str, Any]] = []
    parse_warning: str | None = None
    mq5_block: dict[str, Any] | None = None
    params: list[dict[str, Any]] = []

    if mq5_path is None:
        diagnostics.append({
            "code": "missing_mq5",
            "level": "error",
            "message": "Aucun fichier .mq5 trouvé pour cet EA",
        })
        if set_path:
            params = ea_import.parse_set_file(str(set_path))
            source = "set"
        else:
            source = "manual"
    else:
        try:
            mq5_block = analyze_mq5_path(mq5_path)
            diagnostics.extend(mq5_block.get("diagnostics") or [])
            params = list(mq5_block.get("parameters") or [])
            if not params:
                parse_warning = (
                    ".mq5 trouvé mais aucun input parsable — vérifiez includes "
                    "ou fournissez un .set"
                )
                source = "mq5_empty"
            if set_path and params:
                params = ea_import.merge_set_values_into_params(
                    params, ea_import.parse_set_file(str(set_path))
                )
                if "+set" not in source:
                    source = f"{source}+set" if source != "set" else "set"
            elif set_path and not params:
                params = ea_import.parse_set_file(str(set_path))
                source = "set"
                parse_warning = None
        except Exception as e:  # noqa: BLE001
            diagnostics.append({
                "code": "parse_error",
                "level": "error",
                "message": str(e),
            })
            source = "mq5_error"

    confidence = _compute_confidence(diagnostics)

    return {
        "version": _CATALOG_VERSION,
        "scanned_at": _now_iso(),
        "strategy_id": sid,
        "ea_path": str(ex5_path),
        "ea_name": ex5_path.name,
        "ea_hash": _file_hash(ex5_path),
        "mq5_path": str(mq5_path) if mq5_path else None,
        "set_path": str(set_path) if set_path else None,
        "set_hash": _file_hash(set_path),
        "param_source": source,
        "param_count": len(params),
        "parse_warning": parse_warning,
        "confidence": confidence,
        "diagnostics": diagnostics,
        "mq5_analysis": mq5_block,
        "parameters": params,
    }


def catalog_path_for_strategy(strategy_id: str) -> Path:
    return REPO_ROOT / "strategies" / strategy_id / "param_catalog.json"


def save_param_catalog(strategy_id: str, catalog: dict[str, Any]) -> Path:
    path = catalog_path_for_strategy(strategy_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(catalog, indent=2, default=str, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def load_param_catalog(strategy_id: str) -> dict[str, Any] | None:
    path = catalog_path_for_strategy(strategy_id)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def analyze_and_save(
    ex5_path: Path,
    folder_root: Path,
    *,
    strategy_id: str | None = None,
    recursive: bool = True,
) -> dict[str, Any]:
    catalog = analyze_ex5(
        ex5_path, folder_root, strategy_id=strategy_id, recursive=recursive,
    )
    save_param_catalog(catalog["strategy_id"], catalog)
    return catalog
