"""Pytest fixtures for onegrab test suite."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def sample_root() -> Path:
    """Return parent directory containing sample notebooks."""
    root = Path(__file__).parent / "samples"
    sample_nb = root / "Notebook created on OneNote App"
    if not sample_nb.is_dir():
        pytest.skip(f"Sample notebook not found at {sample_nb}")
    return root
