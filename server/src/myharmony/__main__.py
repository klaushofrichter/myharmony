"""Command line.

    python -m myharmony                       run the server (configured by environment variables;
                                              MYHARMONY_SIMULATE=1: no hardware, commands only logged)
    python -m myharmony check CONFIG.yaml     dry-run every activity, no hardware needed
    python -m myharmony check CONFIG.yaml --activity ID
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from myharmony.config.model import ConfigError
from myharmony.config.store import load_config


def _ir_link():
    """The IR device from MYHARMONY_IR_URL and MYHARMONY_IR_TOKEN_FILE, or None."""
    from myharmony.ir.link import IrLink

    url = os.environ.get("MYHARMONY_IR_URL")
    token_file = os.environ.get("MYHARMONY_IR_TOKEN_FILE")
    if not url and not token_file:
        return None
    if not url or not token_file:
        raise ValueError("set both MYHARMONY_IR_URL and MYHARMONY_IR_TOKEN_FILE, or neither")
    try:
        token = Path(token_file).expanduser().read_text().strip()
    except OSError as e:
        raise ValueError(f"cannot read MYHARMONY_IR_TOKEN_FILE: {e.strerror}") from None
    return IrLink(url, token)


def _denon():
    """The receiver from MYHARMONY_DENON_HOST (host or host:port), or None."""
    from myharmony.drivers.denon_avr import DenonAvrDriver

    setting = os.environ.get("MYHARMONY_DENON_HOST")
    if not setting:
        return None
    host, _, port = setting.partition(":")
    if not host or not (port or "23").isdecimal():
        raise ValueError("MYHARMONY_DENON_HOST must be an address, such as 192.0.2.10")
    return DenonAvrDriver(host, int(port or 23))


def serve() -> int:
    import uvicorn

    from myharmony.api.app import create_app
    from myharmony.drivers.esp_ir import EspIrDriver

    secret = os.environ.get("MYHARMONY_SECRET")
    if not secret:
        print("MYHARMONY_SECRET must be set", file=sys.stderr)
        return 2
    simulate = os.environ.get("MYHARMONY_SIMULATE", "0") == "1"
    if simulate:
        print("SIMULATION MODE: commands are logged, nothing is sent to devices", file=sys.stderr)
    try:
        link = None if simulate else _ir_link()
        denon = None if simulate else _denon()
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 2
    for name in ("MYHARMONY_IR_URL", "MYHARMONY_DENON_HOST"):
        if simulate and os.environ.get(name):
            print(f"{name} is ignored in simulation mode", file=sys.stderr)
    host, _, port = os.environ.get("MYHARMONY_BIND", "127.0.0.1:8080").rpartition(":")
    app = create_app(
        Path(os.environ.get("MYHARMONY_CONFIG", "/data/config.yaml")),
        Path(os.environ.get("MYHARMONY_STATE", "/data/state.json")),
        secret,
        drivers=[EspIrDriver(link), *([denon] if denon else [])],
        ir_link=link,
        cookie_secure=os.environ.get("MYHARMONY_COOKIE_SECURE", "1") == "1",
        simulate=simulate,
        web_dir=Path(os.environ["MYHARMONY_WEB_DIR"]) if os.environ.get("MYHARMONY_WEB_DIR") else None,
    )
    uvicorn.run(app, host=host, port=int(port))
    return 0


def check(config_path: str, activity: str | None) -> int:
    from myharmony.simulate import report

    try:
        config = load_config(Path(config_path))
    except (OSError, ConfigError) as e:
        print(f"cannot load {config_path}: {e}", file=sys.stderr)
        return 1
    if activity is not None and activity not in config.activities:
        known = ", ".join(config.activities) or "(none)"
        print(f"unknown activity {activity!r}; known: {known}", file=sys.stderr)
        return 1
    print(report(config, only=activity), end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="myharmony")
    sub = parser.add_subparsers(dest="cmd")
    p_check = sub.add_parser("check", help="dry-run a config: what each activity and button sends")
    p_check.add_argument("config")
    p_check.add_argument("--activity", help="only this activity id")
    args = parser.parse_args(argv)
    if args.cmd == "check":
        return check(args.config, args.activity)
    return serve()


if __name__ == "__main__":
    sys.exit(main())
