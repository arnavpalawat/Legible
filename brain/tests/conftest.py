"""Shared fixtures for brain tests. No network, no GPU."""

from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.fixture(autouse=True)
def _no_string(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never reach the paid String browser from tests."""
    monkeypatch.delenv("STRING_API_KEY", raising=False)
    monkeypatch.delenv("BRAIN_USE_STRING", raising=False)


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "model: needs the local Qwen model (skip with -m 'not model')")
