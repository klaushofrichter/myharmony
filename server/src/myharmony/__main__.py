"""Run the server: `python -m myharmony` (configuration via environment variables)."""

import os
import sys
from pathlib import Path

import uvicorn

from myharmony.api.app import create_app
from myharmony.drivers.fake import FakeDriver


def main() -> None:
    secret = os.environ.get("MYHARMONY_SECRET")
    if not secret:
        print("MYHARMONY_SECRET must be set", file=sys.stderr)
        sys.exit(2)
    host, _, port = os.environ.get("MYHARMONY_BIND", "127.0.0.1:8080").rpartition(":")
    app = create_app(
        Path(os.environ.get("MYHARMONY_CONFIG", "/data/config.yaml")),
        Path(os.environ.get("MYHARMONY_STATE", "/data/state.json")),
        secret,
        drivers=[FakeDriver()],  # real drivers arrive in Plan 3
        cookie_secure=os.environ.get("MYHARMONY_COOKIE_SECURE", "1") == "1",
    )
    uvicorn.run(app, host=host, port=int(port))


if __name__ == "__main__":
    main()
