from pathlib import Path

import pytest
import yaml

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def basic_raw() -> dict:
    return yaml.safe_load((FIX / "config-basic.yaml").read_text())
