"""Shared pytest fixtures."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from autobacktests import folder as ab_folder
from autobacktests import status as ab_status


@pytest.fixture
def tmp_tests_root(tmp_path, monkeypatch):
    root = tmp_path / "test_runs"
    root.mkdir()
    monkeypatch.setattr(ab_folder, "TESTS_ROOT", root)
    monkeypatch.setattr(ab_status, "TESTS_ROOT", root)
    monkeypatch.setattr(ab_status, "LOCK_FILE", root / ".running.lock")
    monkeypatch.setattr(ab_status, "LOCKS_DIR", root / ".locks")
    return root


@pytest.fixture
def client(tmp_tests_root, monkeypatch):
    from fastapi.testclient import TestClient

    from autobacktests_api.main import app

    return TestClient(app)


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Legacy fixture name kept for copied tests that expect `db`."""
    return tmp_path
