"""Per-run provenance manifest with full SHA-256 integrity evidence."""

from __future__ import annotations

import ctypes
import json
import os
import platform
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from autobacktests.models import BaselineResult
from mt5.preflight import resolve_expert_ex5
from utils.config_loader import REPO_ROOT

PROVENANCE_FILENAME = "provenance.json"
PROVENANCE_VERSION = 1
_ARTIFACT_SUFFIXES = {
    ".html", ".htm", ".xml", ".json", ".jsonl", ".ini", ".set", ".log",
    ".xlsx", ".pptx",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_file(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    import hashlib

    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _file_descriptor(path: Path) -> dict[str, Any]:
    resolved = Path(path).resolve()
    stat = resolved.stat()
    return {
        "path": str(resolved),
        "size": stat.st_size,
        "modified_at": datetime.fromtimestamp(
            stat.st_mtime,
            timezone.utc,
        ).isoformat(timespec="seconds"),
        "sha256": sha256_file(resolved),
    }


def _run_git(*args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def git_provenance() -> dict[str, Any]:
    status = _run_git("status", "--porcelain")
    return {
        "commit_sha": _run_git("rev-parse", "HEAD"),
        "branch": _run_git("branch", "--show-current"),
        "dirty": bool(status),
        "changed_paths": status.splitlines() if status else [],
    }


class _VSFixedFileInfo(ctypes.Structure):
    _fields_ = [
        ("dwSignature", ctypes.c_uint32),
        ("dwStrucVersion", ctypes.c_uint32),
        ("dwFileVersionMS", ctypes.c_uint32),
        ("dwFileVersionLS", ctypes.c_uint32),
        ("dwProductVersionMS", ctypes.c_uint32),
        ("dwProductVersionLS", ctypes.c_uint32),
        ("dwFileFlagsMask", ctypes.c_uint32),
        ("dwFileFlags", ctypes.c_uint32),
        ("dwFileOS", ctypes.c_uint32),
        ("dwFileType", ctypes.c_uint32),
        ("dwFileSubtype", ctypes.c_uint32),
        ("dwFileDateMS", ctypes.c_uint32),
        ("dwFileDateLS", ctypes.c_uint32),
    ]


def windows_file_version(path: Path) -> str | None:
    if os.name != "nt":
        return None
    try:
        version = ctypes.windll.version  # type: ignore[attr-defined]
        size = version.GetFileVersionInfoSizeW(str(path), None)
        if not size:
            return None
        buffer = ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(str(path), 0, size, buffer):
            return None
        pointer = ctypes.c_void_p()
        length = ctypes.c_uint()
        if not version.VerQueryValueW(
            buffer,
            "\\",
            ctypes.byref(pointer),
            ctypes.byref(length),
        ):
            return None
        info = ctypes.cast(
            pointer,
            ctypes.POINTER(_VSFixedFileInfo),
        ).contents
        return ".".join(str(part) for part in (
            info.dwFileVersionMS >> 16,
            info.dwFileVersionMS & 0xFFFF,
            info.dwFileVersionLS >> 16,
            info.dwFileVersionLS & 0xFFFF,
        ))
    except (AttributeError, OSError, ValueError):
        return None


def _terminal_path(instance_path: Path) -> Path:
    for name in ("terminal64.exe", "terminal.exe"):
        candidate = Path(instance_path) / name
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(f"MT5 terminal executable not found in {instance_path}")


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=path.name + ".",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(
                dict(payload),
                stream,
                indent=2,
                default=str,
                ensure_ascii=False,
            )
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return path


def load_provenance(folder: Path) -> dict[str, Any] | None:
    path = Path(folder) / PROVENANCE_FILENAME
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def initialize_provenance(
    folder: Path,
    config: Mapping[str, Any],
) -> Path:
    folder = Path(folder).resolve()
    existing = load_provenance(folder) or {}
    config_path = folder / "config.json"
    inputs: dict[str, Any] = {}
    if config_path.is_file():
        inputs["run_config"] = _file_descriptor(config_path)
    requirements = REPO_ROOT / "requirements.txt"
    if requirements.is_file():
        inputs["requirements"] = _file_descriptor(requirements)
    manifest = {
        "version": PROVENANCE_VERSION,
        "run_id": config.get("run_id") or folder.name,
        "created_at": existing.get("created_at") or _now_iso(),
        "updated_at": _now_iso(),
        "execution": {
            "state": "initialized",
            "execution_authorized": False,
            "research_only": True,
        },
        "source_control": git_provenance(),
        "environment": {
            "python": sys.version,
            "platform": platform.platform(),
        },
        "inputs": inputs,
        "mt5": {},
        "baseline": {"status": "pending", "required": True},
        "artifacts": {},
    }
    return _atomic_write_json(folder / PROVENANCE_FILENAME, manifest)


def record_execution_context(
    folder: Path,
    *,
    strategy_config_path: Path,
    strategy_cfg: Mapping[str, Any],
    instance_path: Path,
    instance_id: str,
) -> Path:
    folder = Path(folder).resolve()
    manifest = load_provenance(folder) or {}
    terminal = _terminal_path(instance_path)
    ea_name = str((strategy_cfg.get("strategy") or {}).get("ea_name") or "")
    expert = resolve_expert_ex5(instance_path, ea_name)
    inputs = dict(manifest.get("inputs") or {})
    inputs["strategy_config"] = _file_descriptor(strategy_config_path)
    inputs["expert"] = _file_descriptor(expert)
    manifest["inputs"] = inputs
    manifest["mt5"] = {
        "instance_id": instance_id,
        "instance_path": str(Path(instance_path).resolve()),
        "portable": (Path(instance_path) / "portable").is_file(),
        "terminal": _file_descriptor(terminal),
        "terminal_file_version": windows_file_version(terminal),
    }
    manifest["updated_at"] = _now_iso()
    return _atomic_write_json(folder / PROVENANCE_FILENAME, manifest)


def collect_artifact_hashes(folder: Path) -> dict[str, dict[str, Any]]:
    folder = Path(folder).resolve()
    rows: dict[str, dict[str, Any]] = {}
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(folder).as_posix()
        if relative == PROVENANCE_FILENAME or relative == "status.json":
            continue
        if path.suffix.lower() not in _ARTIFACT_SUFFIXES:
            continue
        descriptor = _file_descriptor(path)
        descriptor["path"] = relative
        rows[relative] = descriptor
    return rows


def record_baseline(
    folder: Path,
    result: BaselineResult,
) -> Path:
    folder = Path(folder).resolve()
    manifest = load_provenance(folder) or {}
    manifest["baseline"] = {
        "status": "passed",
        "required": True,
        "model": result.model,
        "optimization": False,
        "params": result.params,
        "evidence": result.evidence,
        "metrics": result.metrics,
        "report": _file_descriptor(result.report_path),
    }
    manifest["execution"] = {
        **dict(manifest.get("execution") or {}),
        "state": "baseline_passed",
    }
    manifest["artifacts"] = collect_artifact_hashes(folder)
    manifest["updated_at"] = _now_iso()
    return _atomic_write_json(folder / PROVENANCE_FILENAME, manifest)


def record_baseline_failure(
    folder: Path,
    error: BaseException | str,
) -> Path | None:
    folder = Path(folder).resolve()
    manifest = load_provenance(folder)
    if manifest is None:
        return None
    manifest["baseline"] = {
        "status": "failed",
        "required": True,
        "model": "every_tick_real",
        "optimization": False,
        "error": str(error),
    }
    manifest["execution"] = {
        **dict(manifest.get("execution") or {}),
        "state": "baseline_failed",
    }
    manifest["artifacts"] = collect_artifact_hashes(folder)
    manifest["updated_at"] = _now_iso()
    return _atomic_write_json(folder / PROVENANCE_FILENAME, manifest)


def finalize_provenance(
    folder: Path,
    *,
    outcome: str,
    error: str | None,
) -> Path | None:
    folder = Path(folder).resolve()
    manifest = load_provenance(folder)
    if manifest is None:
        return None
    baseline = manifest.get("baseline") or {}
    state = "finished" if not error else "failed"
    manifest["execution"] = {
        **dict(manifest.get("execution") or {}),
        "state": state,
        "outcome": outcome,
        "error": error,
        "execution_authorized": False,
        "research_only": True,
        "baseline_gate_passed": baseline.get("status") == "passed",
        "finalized_at": _now_iso(),
    }
    manifest["artifacts"] = collect_artifact_hashes(folder)
    manifest["updated_at"] = _now_iso()
    return _atomic_write_json(folder / PROVENANCE_FILENAME, manifest)
