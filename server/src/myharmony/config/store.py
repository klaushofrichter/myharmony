"""Load and save the YAML configuration file (atomic writes)."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import yaml
from pydantic import ValidationError

from myharmony.config.model import Config, ConfigError


def parse_config_yaml(text: str) -> Config:
    return validate_raw(load_yaml(text))


def load_yaml(text: str):
    try:
        return yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"invalid YAML: {e}") from e


def validate_raw(raw) -> Config:
    """Validate plain data as a Config; ConfigError lists every problem, one per line."""
    try:
        return Config.model_validate(raw)
    except ValidationError as e:
        # A ConfigError raised in the model validator arrives wrapped.
        messages = []
        for err in e.errors():
            ctx_err = (err.get("ctx") or {}).get("error")
            if isinstance(ctx_err, ConfigError):
                messages.append(str(ctx_err))
            else:
                loc = ".".join(str(x) for x in err["loc"])
                messages.append(f"{loc}: {err['msg']}")
        raise ConfigError("\n".join(messages)) from e


def load_config(path: Path) -> Config:
    return parse_config_yaml(Path(path).read_text())


def dump_config_yaml(config: Config) -> str:
    data = config.model_dump(mode="json", exclude_defaults=True)
    data["version"] = config.version
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def atomic_write_text(path: Path, text: str) -> None:
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def save_config(config: Config, path: Path) -> None:
    atomic_write_text(path, dump_config_yaml(config))
