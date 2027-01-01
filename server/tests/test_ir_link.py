"""The link to the IR device, against a fake board on a real local WebSocket."""

import asyncio
import logging
import time

import pytest
from fake_board import FakeBoard

from myharmony.ir.link import IrLink, LinkError

SIGNAL = {"carrier": 38000, "intro": [500, 20000], "repeat": [500, 20000]}


def link_to(board: FakeBoard, token: str | None = None, **kw) -> IrLink:
    kw = {"answer_s": 0.3, "waits": (0.02, 0.1)} | kw
    return IrLink(board.url, token or board.token, **kw)


async def until(check, seconds=2.0):
    end = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < end, "timed out"
        await asyncio.sleep(0.01)


@pytest.fixture
async def board():
    async with FakeBoard() as b:
        yield b


@pytest.fixture
async def link(board):
    link = link_to(board)
    await link.start()
    await until(lambda: link.status()["connected"])
    yield link
    await link.stop()


async def test_connects_and_knows_the_device(board, link):
    s = link.status()
    assert s["configured"] and s["error"] is None
    assert s["device"]["board"] == "fake" and "id" not in s["device"]


async def test_request_and_refusal(board, link):
    await link.request("ir.send", **SIGNAL, count=0)
    assert [k for k, _ in board.played] == ["send"]
    with pytest.raises(LinkError) as e:
        await link.request("ir.send", **SIGNAL | {"carrier": 1}, count=0)
    assert e.value.code == "invalid"


async def test_answers_find_their_request(board, link):
    learning = asyncio.create_task(link.request("ir.learn", timeout_ms=1000, answer_s=2))
    await board.learning()
    await link.request("ir.send", **SIGNAL, count=0)  # answered while learning goes on
    board.press([[1, 2, 3]], [9])
    assert (await learning)["frames"] == [[1, 2, 3]]


async def test_wrong_token_is_explained_and_never_shown(board, caplog):
    caplog.set_level(logging.DEBUG, logger="myharmony")
    link = link_to(board, token="wrong-token-value")
    await link.start()
    await until(lambda: link.status()["error"])
    assert "token" in link.status()["error"] and not link.status()["connected"]
    await link.stop()
    assert "wrong-token-value" not in str(link.status()) + caplog.text
    assert board.clients == 0


async def test_unreachable_device_is_reported(board):
    link = IrLink("ws://127.0.0.1:9/ws", "t", waits=(0.02, 0.1))
    await link.start()
    await until(lambda: link.status()["error"])
    assert "reach" in link.status()["error"]
    with pytest.raises(LinkError) as e:
        await link.request("ir.stop")
    assert e.value.code == "offline"
    await link.stop()


async def test_reconnects_and_plays_nothing_from_before(board, link):
    await board.__aexit__()
    await until(lambda: not link.status()["connected"])
    with pytest.raises(LinkError):
        await link.request("ir.send", **SIGNAL, count=0)
    async with board:
        await until(lambda: link.status()["connected"])
        await asyncio.sleep(0.05)
        assert board.played == []
        await link.request("ir.send", **SIGNAL, count=0)
        assert len(board.played) == 1


async def test_no_answer_drops_the_connection(board, link):
    """Whatever is still on its way must not be played later, and a hold must end."""
    board.silent = True
    with pytest.raises(LinkError) as e:
        await link.request("ir.hold", **SIGNAL)
    assert e.value.code == "no_answer"
    await until(lambda: board.hold_ends == ["link lost"], 0.5)
    board.silent = False
    await until(lambda: link.status()["connected"] and board.clients == 2)
    await link.request("ir.stop")


async def test_a_hold_is_kept_alive_until_it_is_stopped():
    async with FakeBoard(quiet_s=0.2) as board:
        link = link_to(board, keep_s=0.05)
        await link.start()
        await until(lambda: link.status()["connected"])
        await link.request("ir.hold", **SIGNAL)
        await asyncio.sleep(0.5)
        assert board.hold_ends == []
        await link.request("ir.stop")
        kept = board.seen.count("ir.keep")
        await asyncio.sleep(0.15)
        assert board.hold_ends == ["stop"] and board.seen.count("ir.keep") == kept
        await link.stop()


async def test_keeping_a_hold_alive_ends_by_itself():
    async with FakeBoard(quiet_s=0.1, max_hold_s=5) as board:
        link = link_to(board, keep_s=0.01, max_keeps=5)
        await link.start()
        await until(lambda: link.status()["connected"])
        await link.request("ir.hold", **SIGNAL)
        await until(lambda: board.hold_ends == ["silence"], 1)
        await link.stop()


async def test_drop_ends_a_waiting_request_at_once(board, link):
    waiting = asyncio.create_task(link.request("ir.learn", timeout_ms=5000, answer_s=6))
    await board.learning()
    await board.drop()
    with pytest.raises(LinkError) as e:
        await asyncio.wait_for(waiting, 1)
    assert e.value.code == "offline"


async def test_silent_network_is_noticed():
    """The device vanishes without closing the connection (power cut)."""
    async def deaf(reader, writer):  # accepts, then never says anything
        await asyncio.sleep(30)
    server = await asyncio.start_server(deaf, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    link = IrLink(f"ws://127.0.0.1:{port}/ws", "t", answer_s=0.1, waits=(0.02, 0.1))
    await link.start()
    await until(lambda: link.status()["error"], 1)
    await link.stop()
    server.close()


async def test_other_protocol_version_is_refused():
    async with FakeBoard(protocol=2) as board:
        link = link_to(board)
        await link.start()
        await until(lambda: link.status()["error"])
        assert "update the myharmony server" in link.status()["error"]
        with pytest.raises(LinkError):
            await link.request("ir.stop")
        await link.stop()
