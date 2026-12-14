from __future__ import annotations

from pathlib import Path

import pytest

from helpers import EXAMPLES_DIR


@pytest.fixture
def example_csv() -> Path:
    return EXAMPLES_DIR / "rov_ficticio_popa.csv"
