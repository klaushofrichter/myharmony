"""Bench test: two boards on USB, 20 to 50 cm apart, facing each other.

    bench.py <port of board 1> <port of board 2>

Each sends made-up codes that the other must record and decode, in both directions, and
holds must end. Takes a little over a minute. Nothing here is a real device's code.
Needs pyserial and the server's code formats (PYTHONPATH=server/src).
"""

from __future__ import annotations

import json
import sys
import time

import serial

from myharmony.ir.codes import decode, encode

TIMES_EACH = 10
CODES = [
    lambda i: {"protocol": "nec_ext", "address": 0x5AC3, "command": 0x0101 * (i + 1)},
    lambda i: {"protocol": "kaseikyo", "vendor": 0x5AC3, "genre1": 9, "genre2": 6,
               "data": 37 * i + 5, "id": i % 4},
    lambda i: {"protocol": "denon", "address": 0x1D, "command": 0x50 + 7 * i},
    lambda i: {"protocol": "sirc", "bits": 20, "address": 0x1AC3, "command": 11 * i + 3},
]
ODD = [700, 400, 1500, 400, 300, 900, 1100, 600, 300, 30000]  # no known format


class Board:
    def __init__(self, port: str):
        self.port = serial.Serial()
        self.port.port, self.port.baudrate, self.port.timeout = port, 115200, 0.05
        self.port.dtr, self.port.rts = True, False
        self.port.open()
        self.number, self.answers, self.rest = 0, {}, b""

    def start(self, type: str, **fields) -> int:
        self.number += 1
        message = {"id": self.number, "type": type, **fields}
        self.port.write(json.dumps(message).encode() + b"\n")
        return self.number

    def wait(self, number: int, seconds: float = 3) -> dict:
        end = time.monotonic() + seconds
        while number not in self.answers:
            if time.monotonic() > end:
                raise SystemExit(f"{self.port.port}: no answer")
            self.rest += self.port.read(4096)
            *lines, self.rest = self.rest.split(b"\n")
            for text in lines:
                if text.startswith(b"{"):
                    answer = json.loads(text)
                    self.answers[answer["id"]] = answer
        return self.answers.pop(number)

    def ask(self, type: str, **fields) -> dict:
        return self.wait(self.start(type, **fields))

    def listen(self, ms: int = 800) -> int:
        number = self.start("ir.learn", timeout_ms=ms)
        time.sleep(0.03)
        return number


failures: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(f"  {'ok  ' if ok else 'FAIL'} {name}{'' if ok else f'  {detail}'}", flush=True)
    if not ok:
        failures.append(name)


def signal(action: dict) -> dict:
    s = encode(action)
    return {"carrier": s.carrier, "intro": s.intro, "repeat": s.repeat}


def heard(board: Board, number: int) -> dict | None:
    """What one recording contains: a known code, {"raw": times}, or None for silence."""
    answer = board.wait(number, 5)
    if not answer["ok"]:
        return None
    return decode(answer["frames"], answer["gaps"]) or {"raw": answer["frames"]}


def formats(a: Board, b: Board) -> None:
    for make in CODES:
        hits, missed = 0, []
        for i in range(TIMES_EACH):
            number = b.listen()
            assert a.ask("ir.send", **signal(make(i)), count=0)["ok"]
            got = heard(b, number)
            hits += got == make(i)
            if got != make(i):
                missed.append(got)
        check(f"{make(0)['protocol']} {hits}/{TIMES_EACH}", hits == TIMES_EACH, str(missed[:1])[:300])
    number = b.listen()
    a.ask("ir.send", carrier=38000, intro=ODD, repeat=ODD, count=0)
    got = (heard(b, number) or {}).get("raw", [[]])[0]
    near = len(got) == 9 and all(abs(x - y) < 200 for x, y in zip(got, ODD, strict=False))
    check("unknown signal is recorded as sent", near, got)


def holds(a: Board, b: Board) -> None:
    # a Denon code repeats in full: a NEC code repeats as a stub the recorder skips as noise
    one, two = signal(CODES[2](1)), signal(CODES[1](2))
    assert a.ask("ir.hold", **one)["ok"]
    time.sleep(1)
    check("a hold goes on", b.wait(b.listen(400), 5)["ok"])
    assert a.ask("ir.stop")["ok"]
    time.sleep(0.15)
    check("nothing 150 ms after stop", heard(b, b.listen(500)) is None)

    assert a.ask("ir.hold", **one)["ok"]
    time.sleep(0.3)
    number = b.listen()
    assert a.ask("ir.send", **two, count=0)["ok"]
    answer = b.wait(number, 5)
    last = decode(answer["frames"][-1:], answer["gaps"][-1:]) if answer["ok"] else None
    check("another signal gets through during a hold", last == CODES[1](2), answer)
    check("and ends that hold", heard(b, b.listen(400)) is None)

    start = time.monotonic()
    assert a.ask("ir.hold", **one)["ok"]
    time.sleep(9.1 - (time.monotonic() - start))
    check("a forgotten hold still runs after 9 s", b.wait(b.listen(300), 5)["ok"])
    time.sleep(max(0, 10.5 - (time.monotonic() - start)))
    check("and has ended after 10.5 s", heard(b, b.listen(500)) is None)


def limits(a: Board, b: Board) -> None:
    good = {"carrier": 38000, "intro": [500, 20000], "repeat": [500, 20000], "count": 0}
    bad = [{"carrier": 29999}, {"carrier": 60001}, {"intro": [500]}, {"intro": []},
           {"repeat": [500] * 514}, {"intro": [0, 5]}, {"intro": [25000, 500]}, {"count": 21},
           {"intro": "x"}, {"carrier": None}]
    number = b.listen(700)
    answers = [a.ask("ir.send", **{**good, **change}) for change in bad]
    check("bad signals are refused", all(x.get("error") == "invalid" for x in answers), answers)
    check("and nothing was sent", heard(b, number) is None)
    a.port.write(b"not json\n")
    check("nonsense is refused", a.wait(0)["error"] == "invalid")
    check("unknown type", a.ask("ir.nope")["error"] == "unknown_type")
    first, second = a.start("ir.learn", timeout_ms=5000), a.ask("ir.learn", timeout_ms=100)
    check("one recording at a time", second["error"] == "busy")
    a.ask("ir.cancel")
    check("a recording can be cancelled", a.wait(first)["error"] == "cancelled")


def main() -> int:
    boards = [Board(p) for p in sys.argv[1:3]]
    for b in boards:
        b.port.reset_input_buffer()
        b.ask("ir.stop")
    names = [b.ask("hello")["board"] for b in boards]
    for (a, b), title in (((0, 1), "{} to {}"), ((1, 0), "{} to {}")):
        print(title.format(names[a], names[b]), flush=True)
        formats(boards[a], boards[b])
    print(f"holds on {names[0]}", flush=True)
    holds(*boards)
    print(f"limits on {names[0]}", flush=True)
    limits(*boards)
    print("all good" if not failures else f"{len(failures)} failed")
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
