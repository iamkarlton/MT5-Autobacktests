"""Import EAs from physical paths and build strategy config.yaml entries."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from autobacktests.params import (
    enrich_params_with_suggested_ranges,
    load_params_for_ea,
    save_params_to_yaml,
    validate_params,
    yaml_path_for_ea,
)
from utils.config_loader import REPO_ROOT, load_yaml
from utils.exceptions import ConfigError

_SLUG_RE = re.compile(r"[^a-zA-Z0-9_]+")
_MQ5_BUILTIN_TYPES = frozenset({
    "int", "double", "float", "bool", "string", "color", "datetime",
    "ulong", "long", "ushort", "short", "uchar", "char",
})
_MQ5_ENUM_BLOCK_RE = re.compile(
    r"enum\s+(?P<name>\w+)\s*\{(?P<body>.*?)\}",
    re.MULTILINE | re.DOTALL,
)
_MQ5_INPUT_RE = re.compile(
    r"^\s*(?:sinput|input)\s+"
    r"(?!group\b)"
    r"(?P<type>\w+)\s+"
    r"(?P<name>\w+)"
    r"(?:\s*=\s*(?P<value>[^;]+))?"
    r"\s*;",
    re.IGNORECASE | re.MULTILINE,
)
_MQ5_INCLUDE_RE = re.compile(
    r'^\s*#include\s+[<"]([^>"]+)[>"]',
    re.MULTILINE,
)
_MQ5_BUILTIN_ENUM_OPTIONS: dict[str, list[dict[str, str]]] = {
    "ENUM_TIMEFRAMES": [
        {"value": v, "label": v}
        for v in (
            "PERIOD_M1", "PERIOD_M2", "PERIOD_M3", "PERIOD_M4", "PERIOD_M5",
            "PERIOD_M6", "PERIOD_M10", "PERIOD_M12", "PERIOD_M15", "PERIOD_M20",
            "PERIOD_M30", "PERIOD_H1", "PERIOD_H2", "PERIOD_H3", "PERIOD_H4",
            "PERIOD_H6", "PERIOD_H8", "PERIOD_H12", "PERIOD_D1", "PERIOD_W1",
            "PERIOD_MN1",
        )
    ],
}

# Standard MQL5 color constants (input color in .mq5).
_MQL5_COLOR_NAMES: tuple[str, ...] = (
    "clrBlack", "clrDarkGreen", "clrDarkSlateGray", "clrDimGray", "clrGray",
    "clrLightGray", "clrMaroon", "clrOlive", "clrNavy", "clrPurple", "clrTeal",
    "clrDarkRed", "clrDarkOrange", "clrDarkGoldenrod", "clrDarkKhaki",
    "clrDarkBlue", "clrDarkCyan", "clrDarkMagenta", "clrDarkOrchid",
    "clrDarkViolet", "clrDarkSeaGreen", "clrDarkTurquoise", "clrDarkSalmon",
    "clrDarkOliveGreen", "clrDarkSlateBlue", "clrDodgerBlue", "clrGold",
    "clrGreenYellow", "clrYellow", "clrSilver", "clrWhite", "clrRed",
    "clrGreen", "clrBlue", "clrOrange", "clrCyan", "clrMagenta", "clrPink",
    "clrBrown", "clrCoral", "clrAqua", "clrLime", "clrIndigo", "clrViolet",
    "clrTomato", "clrSalmon", "clrKhaki", "clrPlum", "clrSkyBlue",
    "clrSteelBlue", "clrSlateGray", "clrSeaGreen", "clrSienna", "clrTan",
)
_MQL5_COLOR_OPTIONS: list[dict[str, str]] = [
    {"value": v, "label": v} for v in _MQL5_COLOR_NAMES
]


def _slug(value: str) -> str:
    s = _SLUG_RE.sub("_", value.strip().lower()).strip("_")
    return s or "ea"


def _mq5_match_key(name: str) -> str:
    return _slug(name).replace("_", "")


def strategy_id_from_path(path: Path, *, explicit_id: str | None = None) -> str:
    if explicit_id:
        return _slug(explicit_id)
    stem = path.stem if path.suffix else path.name
    return _slug(stem)[:48]


def normalize_file_path(path_str: str, *, allowed_suffixes: tuple[str, ...]) -> Path:
    if not path_str or not str(path_str).strip():
        raise ConfigError("path is required")
    p = Path(path_str.strip()).expanduser().resolve()
    if not p.is_file():
        raise ConfigError(f"file not found: {p}")
    if p.suffix.lower() not in allowed_suffixes:
        raise ConfigError(
            f"expected file type {allowed_suffixes}, got {p.suffix!r} for {p}"
        )
    return p


def normalize_ea_path(path_str: str) -> Path:
    return normalize_file_path(path_str, allowed_suffixes=(".ex5",))


def _clean_path_string(path_str: str) -> str:
    """Strip whitespace and surrounding quotes from pasted Windows paths."""
    s = str(path_str).strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        s = s[1:-1].strip()
    return s.rstrip("\\/")


def normalize_folder_path(path_str: str) -> Path:
    if not path_str or not _clean_path_string(path_str):
        raise ConfigError("folder_path is required")
    p = Path(_clean_path_string(path_str)).expanduser().resolve()
    if not p.is_dir():
        raise ConfigError(f"folder not found: {p}")
    return p


def scan_ea_folder(folder_path: str | Path, *, recursive: bool = True) -> list[Path]:
    """Return all .ex5 files under folder_path."""
    if isinstance(folder_path, Path):
        root = folder_path if folder_path.is_dir() else normalize_folder_path(str(folder_path))
    else:
        root = normalize_folder_path(folder_path)
    pattern = "**/*.ex5" if recursive else "*.ex5"
    return sorted(root.glob(pattern))


def strategy_id_from_ex5(ex5_path: Path, folder_root: Path) -> str:
    """Stable strategy id; disambiguate same stem in different subfolders."""
    try:
        rel = ex5_path.resolve().relative_to(folder_root.resolve())
        parts = list(rel.parts)
    except ValueError:
        parts = [ex5_path.stem]
    stem = ex5_path.stem
    if len(parts) > 1:
        prefix = _slug("_".join(parts[:-1]))
        return _slug(f"{prefix}_{stem}")[:48]
    return _slug(stem)[:48]


def find_param_sources(
    ex5_path: Path,
    folder_root: Path,
    *,
    recursive: bool = True,
) -> tuple[Path | None, Path | None, str]:
    """Locate .set and/or .mq5 for an EA: beside file first, then folder scan."""
    set_path: Path | None = None
    mq5_path: Path | None = None
    set_beside = ex5_path.with_suffix(".set")
    mq5_beside = ex5_path.with_suffix(".mq5")
    if set_beside.is_file():
        set_path = set_beside
    if mq5_beside.is_file():
        mq5_path = mq5_beside
    if mq5_path or set_path:
        if mq5_path and set_path:
            return set_path, mq5_path, "mq5+set"
        if mq5_path:
            return None, mq5_path, "mq5"
        return set_path, None, "set"

    stem = ex5_path.stem

    def _glob(suffix: str) -> list[Path]:
        pat = f"**/{stem}{suffix}" if recursive else f"{stem}{suffix}"
        return sorted(folder_root.glob(pat))

    for candidate in _glob(".set"):
        if candidate.is_file() and candidate != set_beside:
            set_path = candidate
            break
    for candidate in _glob(".mq5"):
        if candidate.is_file() and candidate != mq5_beside:
            mq5_path = candidate
            break
    if mq5_path and set_path:
        return set_path, mq5_path, "mq5+set"
    if mq5_path:
        return None, mq5_path, "mq5"
    if set_path:
        return set_path, None, "set"
    return None, None, "manual"


def merge_set_values_into_params(
    base: list[dict[str, Any]],
    set_params: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Overlay .set values and optimization ranges; keep enum options from base."""
    by_name = {p["name"]: p for p in set_params if p.get("name")}
    out: list[dict[str, Any]] = []
    for p in base:
        d = dict(p)
        s = by_name.get(d["name"])
        if s is None:
            out.append(d)
            continue
        if s.get("value") is not None:
            d["value"] = s["value"]
        for key in ("start", "step", "stop", "optimize"):
            if key in s and s[key] is not None and s[key] != "":
                d[key] = s[key]
        out.append(d)
    return out


def _mq5_index_under(root: Path) -> dict[str, Path]:
    """Map normalized mq5 stem -> path under root."""
    index: dict[str, Path] = {}
    if not root.is_dir():
        return index
    for mq5 in root.rglob("*.mq5"):
        if mq5.is_file():
            index.setdefault(_mq5_match_key(mq5.stem), mq5)
    return index


def resolve_mq5_for_ex5(
    ex5_path: Path,
    folder_root: Path,
    *,
    recursive: bool = True,
) -> tuple[Path | None, Path | None, str]:
    """Locate .set / .mq5 for an ex5, with normalized index fallback."""
    set_path, mq5_path, source = find_param_sources(
        ex5_path, folder_root, recursive=recursive
    )
    if mq5_path is not None:
        return set_path, mq5_path, source

    index = _mq5_index_under(folder_root)
    sid = strategy_id_from_ex5(ex5_path, folder_root)
    mq5 = find_mq5_for_strategy(sid, ex5_path.name, index)
    if mq5 is not None:
        return set_path, mq5, "mq5_index"

    global_index = discover_mq5_index([folder_root])
    mq5 = find_mq5_for_strategy(sid, ex5_path.name, global_index)
    if mq5 is not None:
        return set_path, mq5, "mq5_index"
    return set_path, None, source


def _load_params_for_ex5(
    ex5_path: Path,
    folder_root: Path,
    *,
    recursive: bool,
) -> tuple[list[dict[str, Any]], str, str | None]:
    """Return (params, param_source, parse_warning)."""
    set_path, mq5_path, source = resolve_mq5_for_ex5(
        ex5_path, folder_root, recursive=recursive
    )
    parse_warning: str | None = None

    if mq5_path:
        params = parse_mq5_inputs(str(mq5_path))
        if not params:
            parse_warning = (
                ".mq5 trouvé mais aucun input parsable — vérifiez includes, "
                "input group, ou ajoutez un fichier .set"
            )
            source = "mq5_empty"
        if set_path:
            if params:
                params = merge_set_values_into_params(
                    params, parse_set_file(str(set_path))
                )
                if "+set" not in source and source not in ("mq5_empty", "set"):
                    if source == "mq5_index":
                        source = "mq5_index+set"
                    elif source == "mq5":
                        source = "mq5+set"
                    else:
                        source = f"{source}+set"
            else:
                params = parse_set_file(str(set_path))
                source = "set"
                parse_warning = None
        return params, source, parse_warning

    if set_path:
        return parse_set_file(str(set_path)), "set", None
    return [], "manual", None


def _catalog_preview_fields(catalog: dict[str, Any]) -> dict[str, Any]:
    """Flatten analyzer catalog for folder preview / import rows."""
    mq5_block = catalog.get("mq5_analysis") or {}
    includes_missing = mq5_block.get("includes_missing") or []
    diagnostics = catalog.get("diagnostics") or []
    return {
        "ea_path": catalog.get("ea_path"),
        "ea_name": catalog.get("ea_name"),
        "strategy_id": catalog.get("strategy_id"),
        "mq5_path": catalog.get("mq5_path"),
        "set_path": catalog.get("set_path"),
        "param_count": catalog.get("param_count", 0),
        "param_source": catalog.get("param_source"),
        "parse_warning": catalog.get("parse_warning"),
        "confidence": catalog.get("confidence"),
        "parser_mode": mq5_block.get("parser_mode"),
        "includes_missing_count": len(includes_missing),
        "diagnostics": diagnostics,
        "diagnostic_codes": [d.get("code") for d in diagnostics if d.get("code")],
    }


def preview_ex5_params(
    ex5_path: Path,
    folder_root: Path,
    *,
    recursive: bool = True,
) -> dict[str, Any]:
    """Dry-run param extraction for one .ex5 (used by folder preview)."""
    from autobacktests.ea_analyzer import analyze_ex5

    catalog = analyze_ex5(ex5_path, folder_root, recursive=recursive)
    return _catalog_preview_fields(catalog)


def preview_ea_folder(
    folder_path: str,
    *,
    recursive: bool = True,
    sample_limit: int = 10,
    detail_limit: int | None = None,
) -> dict[str, Any]:
    """Scan folder for .ex5 without importing strategies."""
    root = normalize_folder_path(folder_path)
    ex5_files = scan_ea_folder(root, recursive=recursive)
    limit = detail_limit if detail_limit is not None else len(ex5_files)
    items = [
        preview_ex5_params(ex5, root, recursive=recursive)
        for ex5 in ex5_files[:limit]
    ]
    zero_params = sum(1 for i in items if i["param_count"] == 0)
    return {
        "folder_path": str(root),
        "folder_exists": True,
        "recursive": recursive,
        "total_ex5": len(ex5_files),
        "sample_ex5": [str(p) for p in ex5_files[:sample_limit]],
        "items": items,
        "zero_param_count": zero_params,
    }


def import_strategy_folder(
    folder_path: str,
    *,
    recursive: bool = True,
    strategy_ids: list[str] | None = None,
    ea_paths: list[str] | None = None,
) -> dict[str, Any]:
    """Import .ex5 under folder_path into strategies/<id>/config.yaml.

    When ``strategy_ids`` or ``ea_paths`` is set, only matching files are imported.
    """
    root = normalize_folder_path(folder_path)
    ex5_files = scan_ea_folder(root, recursive=recursive)
    if strategy_ids is not None:
        allowed_ids = {sid.strip().lower() for sid in strategy_ids if sid.strip()}
        ex5_files = [
            ex5 for ex5 in ex5_files
            if strategy_id_from_ex5(ex5, root) in allowed_ids
        ]
    elif ea_paths is not None:
        allowed_paths = {
            str(Path(p).resolve()).lower()
            for p in ea_paths
            if str(p).strip()
        }
        ex5_files = [
            ex5 for ex5 in ex5_files
            if str(ex5.resolve()).lower() in allowed_paths
        ]
    results: list[dict[str, Any]] = []
    imported = updated = failed = 0

    for ex5 in ex5_files:
        sid = strategy_id_from_ex5(ex5, root)
        cfg_path = REPO_ROOT / "strategies" / sid / "config.yaml"
        existed = cfg_path.is_file()
        row: dict[str, Any] = {
            "strategy_id": sid,
            "ea_path": str(ex5),
            "ea_name": ex5.name,
        }
        try:
            from autobacktests.ea_analyzer import analyze_and_save

            catalog = analyze_and_save(ex5, root, strategy_id=sid, recursive=recursive)
            params = list(catalog.get("parameters") or [])
            if params:
                errors = validate_params(params)
                if errors:
                    raise ConfigError("; ".join(errors))
            cfg = _default_strategy_config(sid, ex5, parameters=params)
            cfg["strategy"]["import_folder"] = str(root)
            write_strategy_config(sid, cfg)
            status = "updated" if existed else "imported"
            if status == "updated":
                updated += 1
            else:
                imported += 1
            row.update({
                "status": status,
                "param_source": catalog.get("param_source"),
                "param_count": len(params),
                "parse_warning": catalog.get("parse_warning"),
                "confidence": catalog.get("confidence"),
                "catalog_path": str(
                    __import__(
                        "autobacktests.ea_analyzer",
                        fromlist=["catalog_path_for_strategy"],
                    ).catalog_path_for_strategy(sid)
                ),
                "config_path": str(cfg_path),
            })
        except Exception as e:  # noqa: BLE001
            failed += 1
            row.update({
                "status": "failed",
                "error": str(e),
                "param_source": None,
                "param_count": 0,
            })
        results.append(row)

    return {
        "folder_path": str(root),
        "recursive": recursive,
        "total_ex5": len(ex5_files),
        "imported": imported,
        "updated": updated,
        "failed": failed,
        "results": results,
    }


def _read_text_auto_encoding(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        for enc in ("utf-16", "utf-16-le", "utf-16-be"):
            try:
                return raw.decode(enc)
            except (UnicodeDecodeError, UnicodeError):
                continue
    if len(raw) >= 2 and raw[1] == 0 and raw[0] != 0:
        try:
            return raw.decode("utf-16-le")
        except (UnicodeDecodeError, UnicodeError):
            pass
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return raw.decode("utf-8", errors="replace")


def _coerce_param(
    name: str,
    *,
    value: Any = None,
    start: Any = None,
    step: Any = None,
    stop: Any = None,
    optimize: bool = False,
    ptype: str = "float",
    options: list[dict[str, str]] | None = None,
    source_type: str | None = None,
) -> dict[str, Any]:
    ptype_l = ptype.lower()
    if source_type is None:
        if options or ptype_l == "enum":
            source_type = "enum"
        elif ptype_l == "bool":
            source_type = "bool"
        elif ptype_l == "string":
            source_type = "text"
        else:
            source_type = "numeric"
    out: dict[str, Any] = {
        "name": str(name),
        "type": ptype_l,
        "value": value,
        "start": start,
        "step": step,
        "stop": stop,
        "optimize": bool(optimize),
        "source_type": source_type,
    }
    if options:
        out["options"] = options
    return out


def _parse_enum_body(body: str) -> list[dict[str, str]]:
    """Parse enum constants (line-by-line, commas only before // on each line)."""
    options: list[dict[str, str]] = []
    for raw_line in body.splitlines():
        line = raw_line.split("//", 1)[0].strip()
        if not line or line in ("{", "}"):
            continue
        for part in line.split(","):
            chunk = part.strip().rstrip(",").strip()
            if not chunk:
                continue
            ident = chunk.split("=", 1)[0].strip()
            if ident and re.match(r"^\w+$", ident):
                options.append({"value": ident, "label": ident})
    return options


def _mq5_include_roots(mq5_path: Path) -> list[Path]:
    roots = [mq5_path.parent]
    for candidate in (
        mq5_path.parent / "Include",
        mq5_path.parent.parent / "Include",
    ):
        if candidate.is_dir():
            roots.append(candidate)
    mql5 = mq5_path.parent.parent
    if mql5.name.lower() == "mql5":
        include_dir = mql5 / "Include"
        if include_dir.is_dir():
            roots.append(include_dir)
        experts = mql5 / "Experts"
        if experts.is_dir():
            roots.append(experts)
    return roots


def _mq5_source_bundle(mq5_path: Path, root_text: str) -> str:
    """Main .mq5 text plus #include bodies for enums and inputs."""
    chunks = [root_text]
    seen: set[str] = {str(mq5_path.resolve())}
    include_roots = _mq5_include_roots(mq5_path)

    def _append_includes(text: str) -> None:
        for m in _MQ5_INCLUDE_RE.finditer(text):
            rel = m.group(1).replace("\\", "/")
            for base in include_roots:
                inc_path = (base / Path(rel)).resolve()
                key = str(inc_path)
                if not inc_path.is_file() or key in seen:
                    continue
                seen.add(key)
                inc_text = _read_text_auto_encoding(inc_path)
                chunks.append(inc_text)
                _append_includes(inc_text)
                break

    _append_includes(root_text)
    return "\n".join(chunks)


def parse_mq5_enums(text: str) -> dict[str, list[dict[str, str]]]:
    """Extract enum name -> list of {value, label} from MQL5 source."""
    enums: dict[str, list[dict[str, str]]] = {}
    for m in _MQ5_ENUM_BLOCK_RE.finditer(text):
        enum_name = m.group("name")
        options = _parse_enum_body(m.group("body"))
        if options:
            enums[enum_name] = options
    for name, opts in _MQ5_BUILTIN_ENUM_OPTIONS.items():
        enums.setdefault(name, opts)
    return enums


def parse_set_file(path_str: str) -> list[dict[str, Any]]:
    """Parse MT5 .set lines: Name=value or Name=def||start||step||stop||Y."""
    path = normalize_file_path(path_str, allowed_suffixes=(".set",))
    text = _read_text_auto_encoding(path)
    params: list[dict[str, Any]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(";") or "=" not in line:
            continue
        name, rhs = line.split("=", 1)
        name = name.strip()
        if not name:
            continue
        parts = [p.strip() for p in rhs.split("||")]
        if len(parts) >= 5 and parts[-1].upper() == "Y":
            params.append(
                _coerce_param(
                    name,
                    value=parts[0],
                    start=parts[1],
                    step=parts[2],
                    stop=parts[3],
                    optimize=True,
                    ptype="float",
                )
            )
        elif len(parts) >= 4:
            params.append(
                _coerce_param(
                    name,
                    value=parts[0],
                    start=parts[1],
                    step=parts[2],
                    stop=parts[3],
                    optimize=False,
                    ptype="float",
                )
            )
        else:
            params.append(
                _coerce_param(name, value=parts[0], optimize=False, ptype="float")
            )
    return params


def _mq5_type_to_param_type(mq5_type: str) -> str:
    t = mq5_type.lower()
    if t in ("int", "long", "short", "uchar", "char", "ushort", "ulong"):
        return "int"
    if t in ("double", "float"):
        return "float"
    if t == "bool":
        return "bool"
    if t == "string":
        return "string"
    if t == "color":
        return "enum"
    return "float"


def _parse_mq5_inputs_from_text(
    text: str,
    enums: dict[str, list[dict[str, str]]],
) -> list[dict[str, Any]]:
    params: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for m in _MQ5_INPUT_RE.finditer(text):
        raw_type = m.group("type")
        type_lower = raw_type.lower()
        name = m.group("name")
        if name in seen_names:
            continue
        seen_names.add(name)
        value_group = m.group("value")
        value_raw = value_group.strip() if value_group else ""

        if raw_type in enums:
            value: Any = value_raw or (enums[raw_type][0]["value"] if enums[raw_type] else "")
            params.append(
                _coerce_param(
                    name,
                    value=value,
                    optimize=False,
                    ptype="enum",
                    options=enums[raw_type],
                    source_type="enum",
                )
            )
            continue

        if type_lower not in _MQ5_BUILTIN_TYPES:
            params.append(
                _coerce_param(
                    name,
                    value=value_raw or "",
                    optimize=False,
                    ptype="string",
                    source_type="text",
                )
            )
            continue

        if type_lower == "color":
            params.append(
                _coerce_param(
                    name,
                    value=value_raw.strip() if value_raw else _MQL5_COLOR_NAMES[0],
                    optimize=False,
                    ptype="enum",
                    options=_MQL5_COLOR_OPTIONS,
                    source_type="enum",
                )
            )
            continue

        ptype = _mq5_type_to_param_type(type_lower)
        if not value_raw:
            default_by_type: dict[str, Any] = {
                "bool": False,
                "int": 0,
                "float": 0.0,
                "string": "",
            }
            value = default_by_type.get(ptype, 0)
            source_type = "bool" if ptype == "bool" else ("text" if ptype == "string" else "numeric")
        elif ptype == "bool":
            value = value_raw.lower() in ("true", "1")
            source_type = "bool"
        elif ptype == "int":
            try:
                value = int(float(value_raw))
            except ValueError:
                value = value_raw
            source_type = "numeric"
        elif ptype == "float":
            try:
                value = float(value_raw)
            except ValueError:
                value = value_raw
            source_type = "numeric"
        else:
            value = value_raw.strip('"').strip("'")
            source_type = "text"
            ptype = "string"
        params.append(
            _coerce_param(
                name,
                value=value,
                optimize=False,
                ptype=ptype,
                source_type=source_type,
            )
        )
    return params


def parse_mq5_inputs(path_str: str) -> list[dict[str, Any]]:
    path = normalize_file_path(path_str, allowed_suffixes=(".mq5",))
    text = _read_text_auto_encoding(path)
    bundle = _mq5_source_bundle(path, text)
    enums = parse_mq5_enums(bundle)
    params = _parse_mq5_inputs_from_text(bundle, enums)
    return enrich_params_with_suggested_ranges(params)


def _default_strategy_config(
    strategy_id: str,
    ea_path: Path,
    *,
    parameters: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    ea_name = ea_path.name if ea_path.suffix.lower() == ".ex5" else f"{ea_path.stem}.ex5"
    return {
        "strategy": {
            "id": strategy_id,
            "ea_name": ea_name,
            "ea_path": str(ea_path),
            "source": "imported",
            "description": f"Imported from {ea_path}",
        },
        "universe": {
            "symbols": ["EURUSD"],
            "timeframes": ["H1"],
            "date_range": {"start": "2024-01-01", "end": "2025-01-01"},
        },
        "tester": {
            "model": 1,
            "optimization_mode": 2,
            "forward_mode": 0,
            "spread": 0,
            "deposit": 10000,
            "currency": "USD",
            "leverage": 100,
            "execution_delay": 0,
        },
        "parameters": parameters or [],
    }


def write_strategy_config(strategy_id: str, cfg: dict[str, Any]) -> Path:
    folder = REPO_ROOT / "strategies" / strategy_id
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / "config.yaml"
    out.write_text(
        yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return out


def create_strategy_from_paths(
    *,
    ea_path: str | None = None,
    set_path: str | None = None,
    mq5_path: str | None = None,
    strategy_id: str | None = None,
    parameters: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create or update strategies/<id>/config.yaml from physical files."""
    resolved_ea: Path | None = None
    if ea_path:
        resolved_ea = normalize_ea_path(ea_path)
    elif mq5_path:
        mq5 = normalize_file_path(mq5_path, allowed_suffixes=(".mq5",))
        candidate = mq5.with_suffix(".ex5")
        if candidate.is_file():
            resolved_ea = candidate
        else:
            resolved_ea = mq5
    elif set_path:
        raise ConfigError("set_path alone is not enough — provide ea_path or mq5_path")
    else:
        raise ConfigError("provide at least ea_path")

    sid = strategy_id_from_path(resolved_ea, explicit_id=strategy_id)
    merged_params: list[dict[str, Any]] = []
    if parameters:
        merged_params = list(parameters)
    elif mq5_path:
        merged_params = parse_mq5_inputs(mq5_path)
        if set_path:
            merged_params = merge_set_values_into_params(
                merged_params, parse_set_file(set_path)
            )
    elif set_path:
        merged_params = parse_set_file(set_path)

    if merged_params:
        errors = validate_params(merged_params)
        if errors:
            raise ConfigError("invalid parameters: " + "; ".join(errors))

    cfg = _default_strategy_config(sid, resolved_ea, parameters=merged_params)
    yaml_path = write_strategy_config(sid, cfg)
    catalog_path: str | None = None
    if resolved_ea.suffix.lower() == ".ex5" and not parameters:
        from autobacktests.ea_analyzer import analyze_and_save

        folder_root = resolved_ea.parent
        catalog = analyze_and_save(
            resolved_ea, folder_root, strategy_id=sid, recursive=True,
        )
        catalog_path = str(
            __import__(
                "autobacktests.ea_analyzer",
                fromlist=["catalog_path_for_strategy"],
            ).catalog_path_for_strategy(sid)
        )
        if not merged_params and catalog.get("parameters"):
            merged_params = list(catalog["parameters"])
            cfg = _default_strategy_config(sid, resolved_ea, parameters=merged_params)
            yaml_path = write_strategy_config(sid, cfg)
    return {
        "strategy_id": sid,
        "config_path": str(yaml_path),
        "ea_name": cfg["strategy"]["ea_name"],
        "ea_path": cfg["strategy"]["ea_path"],
        "param_count": len(merged_params),
        "parameters": merged_params,
        "catalog_path": catalog_path,
    }


def _load_strategy_yaml(strategy_id: str) -> dict[str, Any]:
    cfg_path = REPO_ROOT / "strategies" / strategy_id / "config.yaml"
    if not cfg_path.is_file():
        raise ConfigError(f"strategy not found: {strategy_id}")
    try:
        return yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as e:
        raise ConfigError(f"invalid config for {strategy_id}: {e}") from e


def archive_strategy(strategy_id: str) -> dict[str, Any]:
    """Mark a strategy as archived (hidden from active list, files kept)."""
    cfg = _load_strategy_yaml(strategy_id)
    strat = cfg.setdefault("strategy", {})
    archived_at = datetime.now(timezone.utc).isoformat()
    strat["archived"] = True
    strat["archived_at"] = archived_at
    write_strategy_config(strategy_id, cfg)
    return {"id": strategy_id, "archived": True, "archived_at": archived_at}


def restore_strategy(strategy_id: str) -> dict[str, Any]:
    """Restore an archived strategy to the active list."""
    cfg = _load_strategy_yaml(strategy_id)
    strat = cfg.setdefault("strategy", {})
    strat["archived"] = False
    strat.pop("archived_at", None)
    write_strategy_config(strategy_id, cfg)
    return {"id": strategy_id, "archived": False, "archived_at": None}


def archive_all_active_strategies() -> dict[str, Any]:
    """Archive every non-archived strategy (bulk clear of active list)."""
    root = REPO_ROOT / "strategies"
    results: list[dict[str, Any]] = []
    archived_count = 0
    skipped_count = 0
    failed = 0

    if not root.is_dir():
        return {
            "archived_count": 0,
            "skipped_count": 0,
            "failed": 0,
            "results": [],
        }

    for p in sorted(root.iterdir()):
        if not p.is_dir():
            continue
        cfg_path = p / "config.yaml"
        if not cfg_path.is_file():
            continue
        try:
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            cfg = {}
        strat = cfg.get("strategy") or {}
        if bool(strat.get("archived")):
            skipped_count += 1
            results.append({"id": p.name, "status": "skipped"})
            continue
        try:
            out = archive_strategy(p.name)
            archived_count += 1
            results.append({
                "id": p.name,
                "status": "archived",
                "archived_at": out.get("archived_at"),
            })
        except ConfigError as e:
            failed += 1
            results.append({"id": p.name, "status": "failed", "error": str(e)})

    return {
        "archived_count": archived_count,
        "skipped_count": skipped_count,
        "failed": failed,
        "results": results,
    }


def list_strategy_summaries(*, include_archived: bool = False) -> list[dict[str, Any]]:
    root = REPO_ROOT / "strategies"
    if not root.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for p in sorted(root.iterdir()):
        if not p.is_dir():
            continue
        cfg_path = p / "config.yaml"
        if not cfg_path.is_file():
            continue
        try:
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            cfg = {}
        strat = cfg.get("strategy") or {}
        archived = bool(strat.get("archived"))
        if archived and not include_archived:
            continue
        params = cfg.get("parameters") or []
        if isinstance(params, dict):
            param_count = len(params)
        elif isinstance(params, list):
            param_count = len(params)
        else:
            param_count = 0
        parse_warning: str | None = None
        param_source: str | None = strat.get("param_source")
        try:
            from autobacktests.ea_analyzer import load_param_catalog

            catalog = load_param_catalog(p.name)
            if catalog:
                parse_warning = catalog.get("parse_warning")
                param_source = catalog.get("param_source") or param_source
        except Exception:  # noqa: BLE001
            pass
        out.append({
            "id": p.name,
            "ea_name": strat.get("ea_name"),
            "ea_path": strat.get("ea_path"),
            "source": strat.get("source", "builtin"),
            "param_count": param_count,
            "config_path": str(cfg_path),
            "archived": archived,
            "archived_at": strat.get("archived_at"),
            "parse_warning": parse_warning,
            "param_source": param_source,
        })
    return out


def update_strategy_params(strategy_id: str, params: list[dict[str, Any]]) -> Path:
    errors = validate_params(params)
    if errors:
        raise ConfigError("invalid parameters: " + "; ".join(errors))
    return save_params_to_yaml(strategy_id, params)


def resolve_mq5_path_for_strategy(
    ea_id: str,
    mq5_path: str | None = None,
) -> Path:
    """Resolve .mq5 path from explicit argument or strategy ea_path."""
    if mq5_path and str(mq5_path).strip():
        return normalize_file_path(_clean_path_string(mq5_path), allowed_suffixes=(".mq5",))
    cfg = load_yaml(yaml_path_for_ea(ea_id))
    strat = cfg.get("strategy") or {}
    ea_path_str = strat.get("ea_path")
    ea_name = strat.get("ea_name")
    if ea_path_str:
        ea = Path(str(ea_path_str))
        candidate = ea.with_suffix(".mq5")
        if candidate.is_file():
            return candidate
        import_folder = strat.get("import_folder")
        search_roots: list[Path] = []
        if import_folder:
            search_roots.append(Path(str(import_folder)))
        search_roots.extend(default_mq5_search_roots())
        index = discover_mq5_index(search_roots)
        found = find_mq5_for_strategy(ea_id, str(ea_name) if ea_name else None, index)
        if found is not None:
            return found
    raise ConfigError(
        f"no .mq5 found for strategy {ea_id!r} — provide mq5_path in the request body"
    )


def merge_mq5_with_existing_params(
    mq5_params: list[dict[str, Any]],
    existing: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int, list[str]]:
    """Merge parsed .mq5 structure with saved values; return enum count and unmatched names."""
    by_name = {p["name"]: p for p in existing if p.get("name")}
    mq5_names = {p["name"] for p in mq5_params if p.get("name")}
    out: list[dict[str, Any]] = []
    enum_count = 0
    for p in mq5_params:
        d = dict(p)
        old = by_name.get(d["name"])
        if old:
            opts = d.get("options") or []
            if opts:
                allowed = {str(o.get("value")) for o in opts}
                old_val = old.get("value")
                if old_val is not None and str(old_val) in allowed:
                    d["value"] = old_val
            elif old.get("value") is not None:
                d["value"] = old["value"]
            for key in ("optimize", "start", "step", "stop"):
                if key in old and old[key] is not None and old[key] != "":
                    d[key] = old[key]
        if d.get("options") or d.get("source_type") == "enum":
            enum_count += 1
        out.append(d)
    unmatched = sorted(n for n in by_name if n not in mq5_names)
    return out, enum_count, unmatched


def refresh_params_from_mq5(
    ea_id: str,
    mq5_path: str | None = None,
) -> dict[str, Any]:
    """Re-parse .mq5 inputs/enums into strategy YAML; preserve valid existing values."""
    path = resolve_mq5_path_for_strategy(ea_id, mq5_path)
    mq5_params = parse_mq5_inputs(str(path))
    existing = load_params_for_ea(ea_id)
    merged, enum_count, unmatched = merge_mq5_with_existing_params(
        mq5_params, existing
    )
    errors = validate_params(merged)
    if errors:
        raise ConfigError("invalid parameters after mq5 refresh: " + "; ".join(errors))
    save_params_to_yaml(ea_id, merged)
    catalog_path: str | None = None
    try:
        cfg = yaml.safe_load(
            (REPO_ROOT / "strategies" / ea_id / "config.yaml").read_text(encoding="utf-8")
        ) or {}
        ea_path = (cfg.get("strategy") or {}).get("ea_path")
        if ea_path:
            from autobacktests.ea_analyzer import analyze_ex5, save_param_catalog

            ex5 = Path(ea_path)
            if ex5.is_file():
                catalog = analyze_ex5(ex5, ex5.parent, strategy_id=ea_id, recursive=True)
                catalog["parameters"] = merged
                catalog["param_count"] = len(merged)
                save_param_catalog(ea_id, catalog)
                catalog_path = str(
                    __import__(
                        "autobacktests.ea_analyzer",
                        fromlist=["catalog_path_for_strategy"],
                    ).catalog_path_for_strategy(ea_id)
                )
    except (OSError, yaml.YAMLError, TypeError):
        pass
    return {
        "strategy_id": ea_id,
        "mq5_path": str(path),
        "param_count": len(merged),
        "enum_count": enum_count,
        "unmatched": unmatched,
        "parameters": merged,
        "catalog_path": catalog_path,
    }


def default_mq5_search_roots() -> list[Path]:
    """Common MT5 install folders next to this repo."""
    roots: list[Path] = []
    parent = REPO_ROOT.parent
    for candidate in (parent / "MT5",):
        if candidate.is_dir():
            roots.append(candidate)
    for candidate in sorted(parent.glob("MT5 *")):
        if candidate.is_dir():
            roots.append(candidate)
    mt5_inst = REPO_ROOT / "mt5_instances"
    if mt5_inst.is_dir():
        for inst in mt5_inst.iterdir():
            experts = inst / "MQL5" / "Experts"
            if experts.is_dir():
                roots.append(experts)
    return roots


def discover_mq5_index(
    search_roots: list[str | Path] | None = None,
) -> dict[str, Path]:
    """Map normalized EA stem -> .mq5 path (first wins)."""
    roots = [Path(r) for r in (search_roots or default_mq5_search_roots())]
    index: dict[str, Path] = {}
    for root in roots:
        if not root.is_dir():
            continue
        for mq5 in root.rglob("*.mq5"):
            if not mq5.is_file():
                continue
            key = _mq5_match_key(mq5.stem)
            index.setdefault(key, mq5)
    return index


def find_mq5_for_strategy(
    ea_id: str,
    ea_name: str | None,
    index: dict[str, Path],
) -> Path | None:
    """Match strategy id / ea_name to an indexed .mq5 path."""
    keys: list[str] = []
    if ea_name:
        keys.append(_mq5_match_key(ea_name))
    keys.append(_mq5_match_key(ea_id))
    for key in keys:
        if key and key in index:
            return index[key]
    for key in keys:
        if not key:
            continue
        for idx_key, path in index.items():
            if key.endswith(idx_key) or idx_key.endswith(key):
                if len(idx_key) >= 6 or len(key) >= 6:
                    return path
    return None


def refresh_all_params_from_mq5(
    search_roots: list[str | Path] | None = None,
) -> dict[str, Any]:
    """Refresh every registered strategy that has a matching .mq5 on disk."""
    index = discover_mq5_index(search_roots)
    results: list[dict[str, Any]] = []
    refreshed = skipped = failed = 0

    for row in list_strategy_summaries():
        sid = row["id"]
        ea_name = row.get("ea_name")
        mq5 = find_mq5_for_strategy(sid, ea_name, index)
        entry: dict[str, Any] = {
            "strategy_id": sid,
            "ea_name": ea_name,
            "status": "skipped",
        }
        if mq5 is None:
            entry["reason"] = "no .mq5 found"
            skipped += 1
            results.append(entry)
            continue
        try:
            out = refresh_params_from_mq5(sid, str(mq5))
            entry.update({
                "status": "refreshed",
                "mq5_path": out["mq5_path"],
                "param_count": out["param_count"],
                "enum_count": out["enum_count"],
                "unmatched": out["unmatched"],
            })
            refreshed += 1
        except (ConfigError, OSError, yaml.YAMLError) as e:
            entry["status"] = "failed"
            entry["mq5_path"] = str(mq5)
            entry["error"] = str(e)
            failed += 1
        results.append(entry)

    return {
        "search_roots": [str(r) for r in (search_roots or default_mq5_search_roots())],
        "mq5_files_indexed": len(index),
        "total_strategies": len(results),
        "refreshed": refreshed,
        "skipped": skipped,
        "failed": failed,
        "results": results,
    }
