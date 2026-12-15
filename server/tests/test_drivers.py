import pytest

from myharmony.config.model import Device
from myharmony.drivers.base import DriverError, DriverRegistry
from myharmony.drivers.fake import FakeDriver


class IpDriver(FakeDriver):
    name = "ip"


def dev(commands):
    return Device(name="d", drivers=["ip", "fake"], commands=commands)


def test_registry_prefers_first_driver_with_mapping():
    reg = DriverRegistry([FakeDriver(), IpDriver()])
    drv, action = reg.resolve("d", dev({"Up": {"fake": {"code": 1}}}), "Up")
    assert drv.name == "fake" and action == {"code": 1}
    drv, _ = reg.resolve("d", dev({"Up": {"fake": {}, "ip": {}}}), "Up")
    assert drv.name == "ip"


def test_registry_skips_unregistered_driver():
    reg = DriverRegistry([FakeDriver()])
    drv, _ = reg.resolve("d", dev({"Up": {"ip": {}, "fake": {}}}), "Up")
    assert drv.name == "fake"


def test_registry_missing_raises():
    reg = DriverRegistry([FakeDriver()])
    with pytest.raises(DriverError, match=r"no driver for d.Up"):
        reg.resolve("d", dev({"Up": {"ip": {}}}), "Up")


async def test_fake_records_calls():
    f = FakeDriver()
    await f.send("tv", {}, command="PowerOn")
    assert await f.hold_start("tv", {}, command="VolumeUp") is False
    await f.hold_stop("tv", {}, command="VolumeUp")
    assert f.calls == [("send", "tv", "PowerOn"), ("hold_start", "tv", "VolumeUp"),
                       ("hold_stop", "tv", "VolumeUp")]


async def test_fake_fail_on_raises():
    f = FakeDriver(fail_on={"tv.PowerOn"})
    with pytest.raises(DriverError):
        await f.send("tv", {}, command="PowerOn")


async def test_fake_get_state():
    f = FakeDriver()
    assert await f.get_state("tv") is None
    f.states["tv"] = {"power": "on"}
    assert await f.get_state("tv") == {"power": "on"}
