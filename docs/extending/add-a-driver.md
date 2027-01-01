# Add a driver

A driver sends commands to devices in one way: infrared, a network protocol, Bluetooth. Write one
only if infrared cannot do what the owner needs, for example because a player has no infrared
receiver. A new TV that understands infrared needs [data, not code](add-a-device.md).

Read these first; together they are the worked example:

| File | What it shows |
|---|---|
| `server/src/myharmony/drivers/base.py` | the interface, class `Driver` |
| `server/src/myharmony/drivers/esp_ir.py` | a complete driver, small because the connection is elsewhere |
| `server/src/myharmony/ir/link.py` | the connection: reconnects, times out, never blocks the server |
| `server/src/myharmony/drivers/denon_avr.py` | a complete driver for a network protocol: it connects at the first command, and `server/tests/fake_denon.py` plays the receiver |
| `server/tests/fake_board.py` | the other side, played by the test |
| `server/tests/test_esp_ir.py` | the driver's tests, through the real engine |

## 1. Decide what an action is

In the setup, a command names a driver and gives it an *action*, which only that driver
understands:

```yaml
drivers: [acme_ip, esp_ir]                     # tried in this order, per command
commands:
  PowerOn: {acme_ip: {key: "PWON"}, esp_ir: {}}
```

The server uses the first driver in `drivers` that is running and has an entry for the command.
So a device can use the network for some commands and infrared for others. Keep actions small
and readable. Secrets such as pairing keys do not belong in them: read them from a file named by
an environment variable, as `MYHARMONY_IR_TOKEN_FILE` in `server/src/myharmony/__main__.py`.

## 2. Write the fake device first

Copy the idea of `server/tests/fake_board.py`: a small server on `127.0.0.1` that speaks the
device's protocol, notes what it received, and can misbehave when a test asks for it: no answer, a
dropped connection, a refusal. Base it on the published protocol and mark what you only assume.
No test may need the real device.

## 3. Write the driver

One file in `server/src/myharmony/drivers/`, with a class that has a `name` and these methods:

| Method | What it must do |
|---|---|
| `problem` | Say why an action cannot be sent, or return `None`. It looks only at the action and the configuration and never at the network: the engine asks it about every step before it sends the first one. |
| `send` | Send one press and return when the device has accepted it. |
| `get_state` | Return what the device says about itself, such as `{"power": "on"}`, or `None` if it cannot be asked. Used only by steps that wait for a state. |
| `hold_start` | Begin a press that lasts and return `True`. Return `False` if the device has no such thing; the engine then sends the command again and again. |
| `hold_stop` | End it. Called only after `hold_start` returned `True`. |

Rules that the engine relies on:

- Every failure is a `DriverError` with one sentence for the owner, naming the device and the
  command. No other exception leaves the driver, and no message contains a code or a secret.
- An empty action (`{}`) means "nothing set yet": `problem` reports it, as `esp_ir` does.
- Everything has a time limit of a few seconds. An activity waits for each command.
- Connect in the background or at the first command, never while the server starts: a device that
  is switched off must not stop the server.
- If a hold loses its connection, the device must stop by itself or the driver must make it stop.

If a library exists, check its license first: the server is MIT, so a GPL library cannot be used
here. See the rules in [AGENTS.md](../../AGENTS.md).

## 4. Register it

Drivers are created in `serve()` in `server/src/myharmony/__main__.py` and handed to `create_app`.
Create yours only if its settings are there, named `MYHARMONY_<NAME>_…`, and say clearly what is
missing if only half of them are. If it keeps a connection open, it has to be started and stopped
with the server: see how `create_app` in `server/src/myharmony/api/app.py` does it for `ir_link`.
Describe the settings in `README.md`.

Simulation mode replaces every driver, so the new commands work there without any change.

## 5. Test it

Test through the engine, as `server/tests/test_esp_ir.py` does with its `rig`:

- a press arrives at the fake device exactly once
- holding starts and stops, also when the connection is lost in between
- an empty or wrong action is refused before anything is sent
- device off, no answer, refusal: each gives a `DriverError` within the time limit
- the fake device comes back, and the next command works without a restart

```bash
cd server
.venv/bin/pytest -q tests/test_drivers.py tests/test_esp_ir.py
```

Then, with the owner and at a time they pick, try the real device.
