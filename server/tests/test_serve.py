"""Startup settings for the IR device."""

import httpx
import pytest
from fake_board import FakeBoard
from test_ir_link import until

from myharmony import __main__ as main_module

URL, TOKEN = "MYHARMONY_IR_URL", "MYHARMONY_IR_TOKEN_FILE"


@pytest.fixture
def serve(monkeypatch, tmp_path):
    """Run serve() without starting a web server; returns (exit code, app or None)."""
    apps = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: apps.append(app))
    monkeypatch.setenv("MYHARMONY_SECRET", "s")
    monkeypatch.setenv("MYHARMONY_CONFIG", str(tmp_path / "c.yaml"))
    monkeypatch.setenv("MYHARMONY_STATE", str(tmp_path / "s.json"))
    for name in (URL, TOKEN, "MYHARMONY_SIMULATE", "MYHARMONY_WEB_DIR"):
        monkeypatch.delenv(name, raising=False)

    def run(**env):
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        return main_module.serve(), (apps[-1] if apps else None)
    return run


async def ir_status(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t",
                                 headers={"Authorization": "Bearer s"}) as c:
        return (await c.get("/api/ir")).json()


async def test_without_a_device(serve):
    code, app = serve()
    assert code == 0 and await ir_status(app) == {"configured": False}


def test_half_a_setting_is_an_error(serve, tmp_path, capsys):
    assert serve(**{URL: "ws://x/ws"})[0] == 2
    assert TOKEN in capsys.readouterr().err


def test_unreadable_token_file_is_an_error(serve, tmp_path, capsys):
    assert serve(**{URL: "ws://x/ws", TOKEN: str(tmp_path / "none")})[0] == 2
    assert TOKEN in capsys.readouterr().err


async def test_connects_while_the_app_runs(serve, tmp_path):
    (tmp_path / "t").write_text("board-token\n")
    async with FakeBoard() as board:
        code, app = serve(**{URL: board.url, TOKEN: str(tmp_path / "t")})
        assert code == 0
        async with app.router.lifespan_context(app):
            await until(lambda: board.clients == 1)
            await until(lambda: "hello" in board.seen)
            assert (await ir_status(app))["configured"]
        await until(lambda: board._client is None)


async def test_simulation_never_connects(serve, tmp_path, capsys):
    import asyncio
    (tmp_path / "t").write_text("board-token\n")
    async with FakeBoard() as board:
        _, app = serve(MYHARMONY_SIMULATE="1", **{URL: board.url, TOKEN: str(tmp_path / "t")})
        async with app.router.lifespan_context(app):
            await asyncio.sleep(0.1)
            assert await ir_status(app) == {"configured": False}
        assert board.clients == 0 and board.seen == []
    assert "ignored in simulation mode" in capsys.readouterr().err


async def test_a_denon_receiver_on_the_network(serve, monkeypatch, capsys):
    from fake_denon import FakeDenon
    monkeypatch.delenv("MYHARMONY_DENON_HOST", raising=False)
    seen = []
    monkeypatch.setattr("myharmony.api.app.create_app",
                        lambda *a, drivers, **kw: seen.append([d.name for d in drivers]))
    serve()
    async with FakeDenon() as box:
        assert serve(MYHARMONY_DENON_HOST=f"127.0.0.1:{box.port}")[0] == 0
        assert box.connections == 0  # only at the first command
    assert serve(MYHARMONY_DENON_HOST="host:port")[0] == 2
    assert "MYHARMONY_DENON_HOST" in capsys.readouterr().err
    serve(MYHARMONY_DENON_HOST="host", MYHARMONY_SIMULATE="1")
    assert seen == [["esp_ir"], ["esp_ir", "denon_avr"], ["esp_ir"]]
