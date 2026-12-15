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


def serve() -> int:
    import uvicorn

    from myharmony.api.app import create_app
    from myharmony.drivers.fake import FakeDriver

    secret = os.environ.get("MYHARMONY_SECRET")
    if not secret:
        print("MYHARMONY_SECRET must be set", file=sys.stderr)
        return 2
    simulate = os.environ.get("MYHARMONY_SIMULATE", "0") == "1"
    if simulate:
        print("SIMULATION MODE: commands are logged, nothing is sent to devices", file=sys.stderr)
    host, _, port = os.environ.get("MYHARMONY_BIND", "127.0.0.1:8080").rpartition(":")
    app = create_app(
        Path(os.environ.get("MYHARMONY_CONFIG", "/data/config.yaml")),
        Path(os.environ.get("MYHARMONY_STATE", "/data/state.json")),
        secret,
        drivers=[FakeDriver()],  # real drivers arrive in Plan 3b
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
