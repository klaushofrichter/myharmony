from pathlib import Path

import pytest
import yaml

from myharmony.config.model import Config

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def basic_raw() -> dict:
    return yaml.safe_load((FIX / "config-basic.yaml").read_text())


def esp_only(raw: dict) -> Config:
    """The basic config as a hardware user would have it: IR codes, no fake driver."""
    for dev in raw["devices"].values():
        dev["drivers"] = ["esp_ir"]
        dev["commands"] = {k: {"esp_ir": {"code": f"{k}-code"}} for k in dev["commands"]}
    return Config.model_validate(raw)
