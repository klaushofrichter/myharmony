# myharmony Server Core — Implementation Plan (Plan 1 of 4)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A tested Python server core: config model, activity engine (diff-based switching, sequences, roles, hold/repeat), Harmony config import, and an authenticated HTTP API, running against a fake driver. No hardware, no real devices.

**Architecture:** Pure, synchronous planning functions (`plan_switch`, `resolve_button`) produce lists of steps; one async `Executor` runs steps through a `DriverRegistry` under a single lock and updates a persisted `StateStore`. FastAPI exposes it. Real drivers (Plan 3), firmware (Plan 2) and deployment (Plan 4) plug into the `Driver` protocol defined here.

**Tech Stack:** Python 3.12, pydantic 2, PyYAML, FastAPI + uvicorn, pytest + pytest-asyncio, httpx (test client), ruff.

**Spec:** `docs/superpowers/specs/2026-12-15-myharmony-design.md` (§6 data model and engine, §7 remote mapping, §5.2 server).

**Later plans (not here):** Plan 2 hardware spikes + ESP32 firmware (after the hardware arrives); Plan 3 real drivers + web UI; Plan 4 Harmony cutover, Kubernetes request + manifests, release.

## Global Constraints

- Repo root `/Users/klaushofrichter/Development/myharmony`; server code under `server/`, package `myharmony` in `server/src/myharmony/`.
- Server + web UI license MIT (root `LICENSE`); `firmware/` will be GPL-2.0 (Plan 2) — do not put firmware code in this plan.
- `backup/` holds the owner's real Hub export incl. account email/ids: it must be in `.gitignore` and never committed. Tests use a small synthetic fixture.
- No code in this plan talks to a real device or the network (other than the local test client).
- Config is one YAML file; state is one JSON file; writes are atomic (write temp file in same dir, `os.replace`).
- Commands for one activity switch or button run sequentially (spec §6, v1: sequential).
- Auth: shared secret from env `MYHARMONY_SECRET`; `POST /api/login` sets cookie `mh_session`; every other `/api/*` route needs that cookie or `Authorization: Bearer <secret>`.
- Hold safety limit `max_hold_ms = 10000`; default repeat interval `repeat_interval_ms = 150`.

## Review Focus

1. A toggle-only power device whose state is `unknown` (first run, state file lost): must not be toggled twice; assume off, toggle once, record on (Harmony's behaviour). Test in Task 4.
2. Starting the activity that is already current: sends nothing. Test in Task 4.
3. A button press arriving while an activity switch is running: waits for the switch, never interleaves commands. Test in Task 5.
4. A held button whose release is never received (radio loss): repeating stops after `max_hold_ms`. Test in Task 5.
5. Config that references a device or command that doesn't exist (e.g. after deleting the PS4): rejected at load with a message naming the activity/button and the missing id, not a crash at press time. Test in Task 2.

---

## File Structure

```
.gitignore                         # backup/, .venv, __pycache__, *.pyc, state files
LICENSE                            # MIT
README.md                          # short: what it is, status, layout
server/pyproject.toml
server/src/myharmony/__init__.py
server/src/myharmony/buttons.py          # Smart Control button names + default role mapping
server/src/myharmony/config/model.py     # pydantic models + cross-reference validation
server/src/myharmony/config/store.py     # load/save YAML atomically
server/src/myharmony/engine/state.py     # DeviceState, StateStore (JSON)
server/src/myharmony/engine/planner.py   # plan_switch()
server/src/myharmony/engine/router.py    # resolve_button()
server/src/myharmony/engine/executor.py  # Executor (lock, delays, repeat, wait_for, hold)
server/src/myharmony/drivers/base.py     # Driver protocol, DriverRegistry
server/src/myharmony/drivers/fake.py     # FakeDriver for tests/dev
server/src/myharmony/importer/harmony.py # Hub export -> Config
server/src/myharmony/api/app.py          # FastAPI app factory + routes + auth
server/src/myharmony/__main__.py         # `python -m myharmony` runs uvicorn
server/tests/fixtures/hub-config-small.json
server/tests/fixtures/config-basic.yaml
server/tests/test_*.py
```

---

### Task 1: Repository skeleton

**Files:** Create `.gitignore`, `LICENSE`, `README.md`, `server/pyproject.toml`, `server/src/myharmony/__init__.py`, `server/tests/test_smoke.py`

**Interfaces:** Produces: package `myharmony` with `__version__ = "0.1.0"`.

- [ ] **Step 1:** `git init` at repo root; create `.gitignore` containing at least `backup/`, `.venv/`, `__pycache__/`, `*.pyc`, `*.state.json`, `.pytest_cache/`.
- [ ] **Step 2:** `LICENSE` = MIT, copyright "2026 Klaus Hofrichter". README: 10–20 lines: purpose, status "early development", layout (`server/`, `firmware/` (GPL-2.0, later), `web/`, `deploy/`, `docs/`).
- [ ] **Step 3:** `pyproject.toml` (hatchling, `requires-python = ">=3.12"`, deps: `pydantic>=2.7`, `pyyaml>=6`, `fastapi>=0.115`, `uvicorn>=0.30`; dev extras: `pytest>=8`, `pytest-asyncio>=0.24`, `httpx>=0.27`, `ruff`); `[tool.pytest.ini_options] asyncio_mode = "auto"`, `testpaths = ["tests"]`.
- [ ] **Step 4:** `test_smoke.py`: `import myharmony; assert myharmony.__version__ == "0.1.0"`.
- [ ] **Step 5:** Run `cd server && python3 -m venv .venv && .venv/bin/pip install -e '.[dev]' && .venv/bin/pytest -q` → `1 passed`.
- [ ] **Step 6:** Verify `git status --short` does not list `backup/`. Commit `chore: repository skeleton`.

---

### Task 2: Config model and store

**Files:** Create `config/model.py`, `config/store.py`, `buttons.py`, `tests/fixtures/config-basic.yaml`, `tests/test_config.py`

**Interfaces — Produces** (all pydantic `BaseModel`, `extra="forbid"`):

```python
# buttons.py
BUTTONS: tuple[str, ...]   # exact names: Off, ActivityMusic, ActivityTV, ActivityMovie,
  # SkipBackward, Rewind, Play, Pause, FastForward, SkipForward, Record, Stop,
  # Red, Green, Yellow, Blue, DVR, Guide, Info, Exit, Menu, VolumeUp, VolumeDown,
  # ChannelUp, ChannelDown, DirectionUp, DirectionDown, DirectionLeft, DirectionRight,
  # Select, Mute, Back, Number0..Number9, Dash, Enter
ROLE_BUTTONS: dict[str, tuple[str, ...]] = {
  "volume": ("VolumeUp", "VolumeDown", "Mute"),
  "navigation": ("DirectionUp","DirectionDown","DirectionLeft","DirectionRight","Select",
                 "Menu","Back","Exit","Guide","Info","Number0",...,"Number9","Dash","Enter"),
  "transport": ("Play","Pause","Stop","Rewind","FastForward","SkipBackward","SkipForward","Record"),
  "channel": ("ChannelUp","ChannelDown"),
}
REPEATING_BUTTONS = {"VolumeUp","VolumeDown","DirectionUp","DirectionDown","DirectionLeft",
                     "DirectionRight","ChannelUp","ChannelDown"}

# config/model.py
class CommandStep(BaseModel):  kind: Literal["command"]="command"; device: str; command: str; repeat: int = 1
class DelayStep(BaseModel):    kind: Literal["delay"]="delay"; delay_ms: int  # >= 0
class WaitForStep(BaseModel):  kind: Literal["wait_for"]="wait_for"; device: str; state: str
                               equals: str; timeout_ms: int = 5000; on_timeout: Literal["abort","continue"]="abort"
Step = Annotated[CommandStep | DelayStep | WaitForStep, Field(discriminator="kind")]

class PowerSpec(BaseModel):    on: str | None = None; off: str | None = None; toggle: str | None = None
                               warmup_ms: int = 0; always_on: bool = False
class Device(BaseModel):       name: str; drivers: list[str]; power: PowerSpec = PowerSpec()
                               inputs: dict[str, str] = {}          # input name -> command name
                               commands: dict[str, dict[str, Any]] = {}  # command -> {driver: action}
class DeviceTarget(BaseModel): power: Literal["on","off"] = "on"; input: str | None = None
class Activity(BaseModel):     name: str; devices: dict[str, DeviceTarget]
                               roles: dict[str, str] = {}          # role -> device id
                               on_start: list[Step] = []; buttons: dict[str, list[Step]] = {}
class Config(BaseModel):       version: Literal[1] = 1
                               devices: dict[str, Device]           # insertion order = power-on order
                               activities: dict[str, Activity] = {}
                               global_buttons: dict[str, str] = {}  # button -> activity id or "off"
                               off_steps: list[Step] = []
class ConfigError(ValueError): ...

# config/store.py
def load_config(path: Path) -> Config        # raises ConfigError with all problems listed
def save_config(config: Config, path: Path) -> None   # atomic
def dump_config_yaml(config: Config) -> str
```

`Config` has a `model_validator(mode="after")` that checks every reference and collects all problems into one `ConfigError`: activity device ids, role targets, `DeviceTarget.input` exists in that device's `inputs`, power/input command names exist in `commands`, every step's `device`/`command`, `global_buttons` targets, button names in `BUTTONS`, role names in `ROLE_BUTTONS`. Message format per problem: `activity 'watch_appletv' button 'Red': unknown device 'ps4'`.

- [ ] **Step 1:** Write `fixtures/config-basic.yaml`: devices `tv` (toggle-only: `power.toggle: PowerToggle`, inputs `HDMI2: InputHdmi2`), `avr` (discrete `on: PowerOn`, `off: PowerOff`, `warmup_ms: 3000`, inputs `MediaPlayer`, `Game`), `appletv` (`always_on: true`), `ps5` (discrete); activities `watch_appletv` (tv on HDMI2, avr on MediaPlayer, appletv on; roles volume→avr, navigation→appletv, transport→appletv) and `play_ps5` (tv on HDMI2, avr on Game, ps5 on; roles volume→avr); `global_buttons: {Off: off, ActivityTV: watch_appletv}`. Commands (all `{fake: {}}`): tv `PowerToggle, InputHdmi2, VolumeUp`; avr `PowerOn, PowerOff, InputMediaPlayer, InputGame, VolumeUp, VolumeDown, Mute`; appletv `DirectionUp, DirectionDown, DirectionLeft, DirectionRight, Select, Menu, Play, Pause`; ps5 `PowerOn, PowerOff`.
- [ ] **Step 2: Write failing tests** in `test_config.py`:
  - `test_load_basic`: `cfg = load_config(FIX/"config-basic.yaml")`; `list(cfg.devices) == ["tv","avr","appletv","ps5"]`; `cfg.activities["play_ps5"].devices["avr"].input == "Game"`.
  - `test_roundtrip`: save to `tmp_path/"c.yaml"`, reload, `== cfg`.
  - `test_unknown_device_in_button_reports_location`: add `buttons: {Red: [{device: ps4, command: X}]}` to `watch_appletv` → `pytest.raises(ConfigError, match=r"activity 'watch_appletv' button 'Red': unknown device 'ps4'")`.
  - `test_multiple_errors_reported_together`: two bad refs → both substrings in `str(exc)`.
  - `test_unknown_button_name_rejected`: button `"Purple"` → `ConfigError` matching `unknown button 'Purple'`.
  - `test_save_is_atomic`: monkeypatch `os.replace` to raise; original file content unchanged afterwards.
- [ ] **Step 3:** Run `pytest tests/test_config.py -q` → fails (import errors).
- [ ] **Step 4:** Implement `buttons.py`, `model.py`, `store.py` per Interfaces.
- [ ] **Step 5:** Run → all pass. Commit `feat(config): model, validation, atomic store`.

---

### Task 3: Device state store and driver interface

**Files:** Create `engine/state.py`, `drivers/base.py`, `drivers/fake.py`, `tests/test_state.py`, `tests/test_drivers.py`

**Interfaces — Produces:**

```python
# engine/state.py
class DeviceState(BaseModel): power: Literal["on","off","unknown"] = "unknown"; input: str | None = None
                              source: Literal["assumed","queried"] = "assumed"
class StateStore:
    def __init__(self, path: Path | None)         # None = in-memory only
    current_activity: str | None                  # None = everything off/idle
    def get(self, device_id: str) -> DeviceState  # unknown default
    def set(self, device_id: str, **changes) -> None
    def all(self) -> dict[str, DeviceState]
    def save(self) -> None                        # atomic JSON; called by Executor after each run
    @classmethod
    def load(cls, path: Path) -> "StateStore"     # missing/corrupt file -> empty store, logs warning

# drivers/base.py
class Driver(Protocol):
    name: str
    async def send(self, device_id: str, action: dict[str, Any], *, command: str) -> None
    async def get_state(self, device_id: str) -> dict[str, str] | None   # None = cannot query
    async def hold_start(self, device_id: str, action: dict[str, Any], *, command: str) -> bool  # False = not supported
    async def hold_stop(self, device_id: str, action: dict[str, Any], *, command: str) -> None
class DriverError(RuntimeError): ...
class DriverRegistry:
    def __init__(self, drivers: Iterable[Driver])
    def resolve(self, device: Device, command: str) -> tuple[Driver, dict[str, Any]]
        # first driver in device.drivers that is registered AND has an entry in device.commands[command];
        # raises DriverError(f"no driver for {device_id}.{command}")

# drivers/fake.py
class FakeDriver:   # name="fake"; records calls; optional scripted state
    calls: list[tuple[str, str, str]]   # (op, device_id, command)  op in {"send","hold_start","hold_stop"}
    states: dict[str, dict[str, str]]   # returned by get_state; missing device -> None
    delay_ms: int = 0                   # simulated latency per send
    fail_on: set[str] = set()           # "device.command" -> raises DriverError
```

- [ ] **Step 1: Failing tests:**
  - `test_state_defaults_unknown`; `test_state_persist_roundtrip` (set tv power on, `current_activity="x"`, save, load → equal); `test_corrupt_state_file_gives_empty_store` (write `"{not json"` → `load` returns store with `current_activity is None`).
  - `test_registry_prefers_first_driver_with_mapping`: device drivers `["ip","fake"]`, command mapped only for `fake` → resolves `fake`; mapped for both → `ip`.
  - `test_registry_missing_raises`.
  - `test_fake_records_calls` and `test_fake_fail_on_raises`.
- [ ] **Step 2:** Run → fail. **Step 3:** Implement. **Step 4:** Run → pass. **Step 5:** Commit `feat(engine): state store and driver interface`.

---

### Task 4: Activity switch planner

**Files:** Create `engine/planner.py`, `tests/test_planner.py`

**Interfaces — Consumes:** `Config`, `DeviceState`, steps from Task 2/3. **Produces:**

```python
class PlannedStep(BaseModel):
    step: Step
    effect: dict[str, str] = {}        # state changes to apply after success, e.g. {"power":"on"} / {"input":"Game"}
    effect_device: str | None = None
def plan_switch(config: Config, states: dict[str, DeviceState],
                target: str | None) -> list[PlannedStep]   # target None = all off
def plan_fix(config: Config, target: str | None) -> list[PlannedStep]
    # Harmony "Help": resend full target state ignoring current states (toggle devices excluded from power)
```

Algorithm (spec §6), in this order:
1. Wanted power per device: in target activity → its `power`; not in it → `off`; `always_on` devices are never powered off.
2. **Power on**, in `config.devices` order, for devices wanted on whose state is not `on`: discrete `on` command if present, else `toggle` only if state is `off` or `unknown` (unknown is assumed off). Effect `power=on`.
3. If any device was powered on: one `DelayStep` = max `warmup_ms` among them (omit if 0).
4. **Inputs**, in device order: target input set and `!= state.input` → that input's command. Effect `input=<name>`.
5. **Power off**, in device order, wanted off and state not `off`: discrete `off` if present; else `toggle` only if state is `on` (unknown + toggle-only → skip, set nothing). Effect `power=off`, `input=None`.
6. Then the target activity's `on_start` (no effects); for target None, `config.off_steps`.

- [ ] **Step 1: Failing tests** (use `config-basic.yaml`; helper `cmds(plan)` → list of `"device.command"` and `"delay:N"`):
  - `test_start_from_all_off`: all states off, target `watch_appletv` → `["tv.PowerToggle","avr.PowerOn","delay:3000","tv.InputHdmi2","avr.InputMediaPlayer"]` (appletv has no `on` command and is `always_on`: nothing sent).
  - `test_switch_only_changes_difference`: states = result of watch_appletv (tv on/HDMI2, avr on/MediaPlayer), target `play_ps5` → `["ps5.PowerOn","avr.InputGame"]` (no delay: ps5 warmup 0; tv untouched).
  - `test_same_activity_sends_nothing`: → `[]` (Review Focus 2).
  - `test_unknown_toggle_device_toggled_once`: tv `unknown` → exactly one `tv.PowerToggle` with effect `power=on` (Review Focus 1).
  - `test_off_skips_unknown_toggle_device_and_always_on`: target None, tv unknown, appletv on → no `tv.*`, no `appletv.*`, contains `avr.PowerOff`.
  - `test_off_toggles_known_on_toggle_device`: tv on → `tv.PowerToggle` with effect `power=off`.
  - `test_fix_resends_everything`: `plan_fix(cfg,"watch_appletv")` includes `avr.PowerOn`, `tv.InputHdmi2`, `avr.InputMediaPlayer`, and no `tv.PowerToggle`.
- [ ] **Step 2:** Run → fail. **Step 3:** Implement. **Step 4:** Run → pass. **Step 5:** Commit `feat(engine): diff-based activity planner`.

---

### Task 5: Button router and executor

**Files:** Create `engine/router.py`, `engine/executor.py`, `tests/test_router.py`, `tests/test_executor.py`

**Interfaces — Produces:**

```python
# router.py
def resolve_button(config: Config, activity: str | None, button: str) -> list[Step] | str | None
    # order: global_buttons (returns activity id or "off" as str) ->
    #        activity.buttons override -> role default (ROLE_BUTTONS; CommandStep(device=role device, command=button))
    #        -> None (unmapped). Role default only if that device has the command.

# executor.py
class RunResult(BaseModel): ok: bool; sent: list[str]; error: str | None = None   # sent = "device.command"
class Executor:
    def __init__(self, config: Config, registry: DriverRegistry, state: StateStore,
                 repeat_interval_ms: int = 150, max_hold_ms: int = 10000)
    async def start_activity(self, target: str | None) -> RunResult   # plan_switch + run + set current_activity + save
    async def fix(self) -> RunResult
    async def press(self, button: str) -> RunResult                  # tap
    async def button_down(self, button: str) -> RunResult            # starts hold for REPEATING_BUTTONS
    async def button_up(self, button: str) -> RunResult
    def reload(self, config: Config) -> None
```

Rules: one `asyncio.Lock` around every run (Review Focus 3). `wait_for` polls `driver.get_state` every 200 ms until `state[step.state] == equals` or timeout; `abort` stops the run with `ok=False, error="timeout waiting for avr.power == on"`; `get_state` returning None counts as not-yet-equal. A `DriverError` stops the run, `ok=False`, effects of earlier steps kept. Hold: for single-`CommandStep` repeating buttons, try `hold_start`; if it returns False, send the command every `repeat_interval_ms` in a background task until `button_up` or `max_hold_ms` (Review Focus 4). Non-repeating `button_down` = `press`; `button_up` for them is a no-op. Global button resolving to an activity id → `start_activity`.

- [ ] **Step 1: Failing router tests:** `Off` → `"off"`; `ActivityTV` → `"watch_appletv"`; `VolumeUp` during `watch_appletv` → `[CommandStep(device="avr", command="VolumeUp")]`; `DirectionUp` during `play_ps5` (no navigation role) → `None`; activity override wins over role; any button with activity None except globals → `None`.
- [ ] **Step 2: Failing executor tests** (FakeDriver, in-memory StateStore):
  - `test_start_activity_updates_state_and_current`.
  - `test_press_during_switch_waits` — FakeDriver `delay_ms=50`; `asyncio.gather(ex.start_activity("watch_appletv"), ex.press("VolumeUp"))` started in that order → `driver.calls` has `avr.VolumeUp` after the last switch command.
  - `test_wait_for_timeout_aborts` — step `wait_for avr power on timeout 300`, fake state never on → `ok is False`, later steps not sent.
  - `test_wait_for_continue` — same with `on_timeout: continue` → later step sent.
  - `test_driver_error_stops_run` — `fail_on={"avr.PowerOn"}` → `ok False`, `tv.PowerToggle` sent and its effect kept.
  - `test_hold_repeats_until_up` — `button_down("VolumeUp")`, sleep 0.5 s, `button_up` → between 2 and 5 sends (interval 150 ms).
  - `test_hold_stops_after_max_hold` — `max_hold_ms=400`, no `button_up`, sleep 1 s → sends stop growing after ~0.4 s.
  - `test_unmapped_button_is_noop` — `RunResult(ok=True, sent=[])`.
  - `test_command_repeat` — activity button override `Red: [{device: avr, command: VolumeUp, repeat: 3}]` → three `avr.VolumeUp` sends.
- [ ] **Step 3:** Run → fail. **Step 4:** Implement. **Step 5:** Run → pass. **Step 6:** Commit `feat(engine): button routing and executor`.

---

### Task 6: Harmony import

**Files:** Create `importer/harmony.py`, `tests/fixtures/hub-config-small.json`, `tests/test_import.py`

**Interfaces — Produces:**

```python
class ImportReport(BaseModel): config: Config; warnings: list[str]
def import_harmony(hub_config: dict, *, renames: dict[str, str] | None = None,
                   driver: str = "esp_ir") -> ImportReport
```

Mapping (from the real export structure: `data.device[]`, `data.activity[]`):
- Device id = slug of `label` (lowercase, non-alnum → `_`, e.g. `"Denon AV Receiver"` → `denon_av_receiver`); `renames` applies to labels first (`{"Sony PS4": "Sony PS5"}`).
- Commands = every `controlGroup[].function[].name` → `{driver: {}}` (codes are learned later; empty action).
- Power: `powerFeatures.PowerOnActions[0].IRCommandName` / `PowerOffActions[0]` → `on` / `off`; if a `PowerToggle` command exists and no `on` → `toggle`. Activities with `isRelativePower: true` for a device → `always_on: true`.
- Inputs: for each activity `fixit[dev].Input` value (e.g. `"HDMI 2"`, `"Media Player"`, `"TV Audio"`, `"Blu-ray"`): input key = value with spaces removed; command = the device command whose lowercase equals `"input" + value.lower().replace(" ", "")` (`InputHdmi2`, `InputMediaPlayer`, `InputTVAudio`, `InputBlu-ray`). No match → warning, input left out.
- Activities: skip id `"-1"` (PowerOff); activity id = slug of label (after renames); devices = fixit entries with `Power == "On"`; roles: `VolumeActivityRole→volume`, `ChannelChangingActivityRole→channel`, `ControlsAppleTVActivityRole|PlayMovieActivityRole|PlayGameActivityRole|SmartTVActivityRole→navigation` and `→transport` (first one present wins); `DisplayActivityRole`, `KeyboardTextEntryActivityRole` → warning "role ignored".
- `global_buttons = {"Off": "off"}`. Result must pass `Config` validation.

- [ ] **Step 1:** Build `hub-config-small.json` by hand (synthetic, no account data): 3 devices (`LG TV` with `PowerOn/PowerOff/InputHdmi2/VolumeUp`, `Denon AV Receiver` with `PowerOn/PowerOff/InputMediaPlayer/Input8K/VolumeUp`, `Sony PS4` with `PowerToggle`), activities `PowerOff` (-1), `Watch Apple TV`-like `Watch TV` (LG HDMI 2, Denon Media Player), `Play PS4` (LG HDMI 2, Denon 8K, PS4 on), roles as in the real export.
- [ ] **Step 2: Failing tests:** `test_import_devices_and_commands`; `test_import_inputs_map_to_commands` (`cfg.devices["denon_av_receiver"].inputs == {"MediaPlayer":"InputMediaPlayer","8K":"Input8K"}`); `test_import_renames_ps4` (`renames={"Sony PS4":"Sony PS5","Play PS4":"Play PS5"}` → device `sony_ps5`, activity `play_ps5` with `avr` input `8K`); `test_import_roles`; `test_import_unknown_input_warns`; `test_import_result_validates`.
- [ ] **Step 3:** Run → fail. **Step 4:** Implement. **Step 5:** Run → pass.
- [ ] **Step 6:** Manual check against the real file (not committed): `python -c` import of `../backup/hub-config.json` with the PS4→PS5 renames prints 7 devices, 7 activities and the warnings list; save as `../backup/imported-config.yaml`. Expected: no validation error.
- [ ] **Step 7:** Commit `feat(import): Harmony hub config importer` (verify `backup/` not staged).

---

### Task 7: HTTP API with authentication

**Files:** Create `api/app.py`, `__main__.py`, `tests/test_api.py`

**Interfaces — Consumes:** `Executor`, `load_config`/`save_config`, `import_harmony`, `StateStore`. **Produces:**

```python
def create_app(config_path: Path, state_path: Path, secret: str,
               drivers: Iterable[Driver]) -> FastAPI
```

Routes (JSON; all except login need auth → 401 otherwise):
- `POST /api/login` body `{"secret": str}` → 204 + cookie `mh_session` (HttpOnly, SameSite=Lax, max-age 400 days; value = HMAC-SHA256(secret, "mh-session-v1") hex); wrong secret → 401. Compare with `hmac.compare_digest`.
- `GET /api/activities` → `[{"id","name"}]` in config order, plus `"current"`.
- `POST /api/activities/{id}/start` (id `off` allowed) → `RunResult`; unknown id → 404.
- `POST /api/fix` → `RunResult`.
- `POST /api/buttons/{name}` body `{"event": "press"|"down"|"up"}` (default press) → `RunResult`; name not in `BUTTONS` → 404.
- `GET /api/state` → `{"current_activity", "devices": {id: DeviceState}}`.
- `GET /api/config` → YAML text (`text/yaml`); `PUT /api/config` YAML body → validate, save atomically, `executor.reload`; invalid → 422 with the `ConfigError` message.
- `POST /api/import/harmony` body = Hub export JSON, query `?apply=false` → `ImportReport` (apply=true also saves).
- `GET /healthz` (no auth) → `{"ok": true}`.

`__main__.py`: reads env `MYHARMONY_CONFIG` (default `/data/config.yaml`), `MYHARMONY_STATE` (`/data/state.json`), `MYHARMONY_SECRET` (required, exit 2 with message if missing), `MYHARMONY_BIND` (default `127.0.0.1:8080`); starts uvicorn with `create_app(..., drivers=[FakeDriver()])` until Plan 3 adds real drivers. Missing config file → starts with empty `Config(devices={})`.

- [ ] **Step 1: Failing tests** (httpx `ASGITransport`, fixture config copied to `tmp_path`): `test_requires_auth` (401 without cookie); `test_login_sets_cookie_and_wrong_secret_401`; `test_bearer_token_works`; `test_start_activity_and_state`; `test_unknown_activity_404`; `test_button_press_routes_volume`; `test_put_invalid_config_422_keeps_old` (old YAML still served after); `test_import_preview_does_not_save`; `test_healthz_no_auth`.
- [ ] **Step 2:** Run → fail. **Step 3:** Implement. **Step 4:** Run full suite `pytest -q` → all pass; `ruff check src tests` → clean.
- [ ] **Step 5:** Manual: `MYHARMONY_SECRET=dev MYHARMONY_CONFIG=../backup/imported-config.yaml MYHARMONY_STATE=/tmp/mh-state.json .venv/bin/python -m myharmony` then `curl -s -H 'Authorization: Bearer dev' localhost:8080/api/activities` lists the imported activities. (FakeDriver only — nothing reaches real devices.)
- [ ] **Step 6:** Commit `feat(api): authenticated HTTP API`.
