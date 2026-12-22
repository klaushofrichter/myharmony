# Talk to Configure Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The owner configures myharmony by talking to Claude Code on the Mac.
To make that work, the server gets focused change, preview, history and undo
endpoints, and the repo gets a local MCP server that turns them into tools.

**Architecture:**
- A new `ConfigService` owns every write:
  - it applies a change to a copy of the setup;
  - validates the whole setup;
  - computes a revision, a summary and a diff;
  - saves atomically, records history and reloads the executor;
  - all of this under one lock.
- HTTP routes (`api/edit_routes.py`) are thin wrappers around it.
- `myharmony.mcp_server` is a stdio MCP server, built on `mcp` 2.x
  `MCPServer`, that talks to those routes over HTTP with `httpx`.

**Tech Stack:**
- Python 3.14, FastAPI, pydantic 2, PyYAML, difflib.
- `mcp>=2.4,<3` and `httpx` (optional extra `mcp`).
- pytest and pytest-asyncio, ruff.

**Spec:** `docs/superpowers/specs/2026-12-22-talk-to-configure-design.md`

## Global Constraints

- **Auth.** All new routes are under `/api` with the existing auth dependency.
  The CSRF middleware is unchanged.
- **Revision:** the first 16 hex digits of the SHA-256 of
  `dump_config_yaml(config)`.
- **Headers:**
  - Revisions go out in the `ETag` header and the JSON `revision` field.
  - `If-Match` is optional; a mismatch is `409`.
  - `If-None-Match: *` on `PUT` means create only; an existing id is `409`.
- **Validation failure** is `422` with body
  `{"detail": "<problems joined by \n>", "problems": [..]}`, and nothing is
  saved or recorded.
- **Dry runs.** `?dry_run=true` on every write saves nothing and records
  nothing.
- **No-op writes.** A write that leaves the revision unchanged returns
  `saved: false`, `summary: "no change"` and is not recorded (undo is the
  exception).
- **History:**
  - It lives in `<config-file>.history/`, as `{seq:06d}.yaml` files plus
    `index.json`.
  - The 100 newest entries are kept and history is addressed by `seq`.
  - Sources come from the `X-Myharmony-Source` header: `api|web|import|mcp`.
    Anything else is treated as `api`. `restore` and `initial` are set only
    by the server.
- **Ids.** Activity and device ids must match `^[a-z0-9_]+$`. `off` is
  reserved for activities. Ids are never renamed.
- **No device commands.** Saving never sends anything to a device.
  Configuration MCP tools never call start or button routes.
- **Payloads.** `GET /api/devices` never includes command payloads. The MCP
  server never calls `GET /api/devices/{id}`.
- **Public-repo rules.**
  - Examples use `<server-url>` and `<secret>`.
  - Nothing comes from `backup/`.
  - The secret never appears in MCP output.
- **Commit trailer** on every commit:

  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_01Ew5DovznqLSE7AD7SLiT2o
  ```

## Review Focus

1. **Concurrent writes** (web save and MCP save at once). The lock makes the
   check, save and reload one step, and the second writer with the old
   `If-Match` gets `409`. Task 1 has `test_concurrent_writes_one_conflicts`.
2. **Hand-written YAML that loads but has duplicate content** (for example a
   restore to an equal version). A no-op is not recorded, but undo still
   advances. Task 3 has `test_undo_to_identical_content_still_advances`.
3. **History directory unwritable or index.json corrupt.** The save still
   succeeds and `history_error` is set; a corrupt index is treated as empty
   and rewritten. Task 3 has `test_corrupt_index_starts_fresh` and
   `test_history_write_failure_does_not_block_save`.
4. **PATCH bodies with unknown fields or wrong types** (Claude makes
   mistakes). These return `422` with readable problems, not `500`. Task 4
   has `test_patch_unknown_field_is_422`.
5. **Deleting a device that is used only in a button step or in `off_steps`.**
   It must be refused with the location named. Task 5 has
   `test_delete_device_used_in_off_steps_refused`.

---

## File Structure

```
server/src/myharmony/config/store.py        # modify: validate_raw(raw) -> Config (shared error flattening)
server/src/myharmony/config/edit.py         # new: revision, summarize, diff, affected activities, WriteResult
server/src/myharmony/config/history.py      # new: History store, undo target
server/src/myharmony/config/service.py      # new: ConfigService (lock, apply, save, record, reload)
server/src/myharmony/api/edit_routes.py     # new: all new routes; add_edit_routes(app, service, auth)
server/src/myharmony/api/app.py             # modify: build ConfigService, route PUT config + import through it
server/src/myharmony/ids.py                 # new: slug() moved from importer, ID_PATTERN
server/src/myharmony/mcp_server.py          # new: Api client + build_server() + main()
server/pyproject.toml                       # modify: extra "mcp", script myharmony-mcp
.mcp.json                                   # new: Claude Code launcher, env-expanded
web/src/lib/api.ts                          # modify: X-Myharmony-Source: web on every request
server/tests/test_edit.py, test_history.py, test_service.py, test_edit_api.py, test_mcp_server.py
README.md                                   # modify: "Configure by talking to Claude" section
.github/workflows/checks.yml                # modify: install .[dev,mcp]
```

---

### Task 1: ConfigService with revisions, diff and conflict checks

**Files:**
- Modify: `server/src/myharmony/config/store.py`
- Create: `server/src/myharmony/config/edit.py`, `server/src/myharmony/config/service.py`
- Modify: `server/src/myharmony/api/app.py` (`PUT /api/config`, `GET /api/config`, `GET /api/activities`)
- Test: `server/tests/test_service.py`, `server/tests/test_api.py`

**Interfaces:**
- Produces (in `store.py`):
  - `validate_raw(raw: dict) -> Config`, which raises `ConfigError` with one
    problem per line. `parse_config_yaml` uses it.
- Produces (in `edit.py`):
  - `revision(config: Config) -> str`
  - `yaml_diff(before: Config, after: Config) -> str`: a `difflib.unified_diff`
    of the dumped YAML with `fromfile="before"` and `tofile="after"`, as one
    string.
  - `affected_activities(before: Config, after: Config) -> list[str]`:
    activity ids in `after` whose dump differs from `before`, or that
    reference (in devices, roles, on_start or button steps) a device whose
    dump differs.
  - `class WriteResult(BaseModel)` with fields:
    - `saved: bool`
    - `revision: str`
    - `previous_revision: str`
    - `summary: str`
    - `diff: str`
    - `affected_activities: dict[str, dict]`, the `check_data(after,
      only=id)["activities"][0]` for each affected id
    - `notes: list[str] = []`
    - `history_error: str | None = None`
- Produces (in `service.py`):
  - `class EditError(Exception)` with `status: int`, `detail: str` and
    `problems: list[str]`.
  - `class ConfigService` with:
    - `__init__(self, path: Path, executor: Executor, history: History | None = None)`
    - property `config -> Config`
    - property `revision -> str`
    - `async def write(self, change: Callable[[dict], list[str] | None], *,
      source: str = "api", if_match: str | None = None, dry_run: bool = False,
      summary: str | None = None) -> WriteResult`
  - `change` mutates a deep copy of `config.model_dump(mode="json")` in place.
    It may return notes, and may raise `EditError` for preconditions.
  - The service:
    1. under `asyncio.Lock`, checks `if_match`;
    2. runs `change`;
    3. calls `validate_raw` (a `ConfigError` becomes
       `EditError(422, problems=lines)`);
    4. builds the result;
    5. if not a dry run and the revision changed: `save_config`, records
       history (Task 3; `None` for now), and calls `executor.reload(after)`.
  - `summary` defaults to `summarize(...)` from Task 2. Until then, use
    `"setup changed"`.
- `app.py`:
  - Builds `service = ConfigService(config_path, executor)`.
  - `PUT /api/config` parses the YAML to a dict (a YAML error gives `422`),
    then calls `service.write` with a change that replaces the whole raw dict
    with it, passing `if_match` and `source`. It returns `200` with the
    `WriteResult`, which changes the status from `204`.
  - The web's `putText` ignores bodies, so this is safe; check that
    `web/src/components/ConfigEditor.svelte` does not depend on `204`.
  - An exception handler maps `EditError` to
    `JSONResponse({"detail": ..., "problems": ...}, status)`.
  - `GET /api/config` and `GET /api/activities` add the `ETag` header and the
    `revision` field. For `GET /api/config`, the ETag header only.

- [ ] **Step 1: Write the failing tests** in `test_service.py`, using the
  basic fixture config written to `tmp_path` and an `Executor` with
  `FakeDriver`:
  - `test_revision_is_stable_and_16_hex`: the same config gives the same
    value and `len == 16`.
  - `test_write_saves_and_reloads`: change `raw["activities"]["watch_appletv"]["name"] = "TV"`.
    `result.saved is True`, the file on disk contains `name: TV`,
    `service.config.activities["watch_appletv"].name == "TV"`,
    `result.previous_revision != result.revision`, and `"+    name: TV"` is
    in `result.diff`.
  - `test_dry_run_saves_nothing`: the file bytes are unchanged,
    `saved is False`, and the revision differs from the current one.
  - `test_invalid_change_raises_422_with_problems`: setting
    `roles.volume = "nope"` raises `EditError` with status 422, and
    `"unknown device 'nope'"` is in one of the problems. The file is
    unchanged.
  - `test_if_match_mismatch_is_409`: `if_match="0"*16` gives `EditError`
    with status 409, and the detail contains the current revision.
  - `test_no_change_is_not_saved`: a no-op change gives `saved is False`,
    `summary == "no change"`, and the file mtime is unchanged.
  - `test_concurrent_writes_one_conflicts`: two
    `asyncio.gather(service.write(..., if_match=r0), service.write(..., if_match=r0))`
    calls with different changes. Exactly one succeeds and the other raises
    409.
  - `test_affected_activities_includes_users_of_changed_device`: changing
    `devices.avr.power.warmup_ms` gives
    `set(result.affected_activities) == {"watch_appletv", "play_ps5"}`.

  In `test_api.py`:
  - `test_put_config_returns_write_result_and_honours_if_match`: `PUT` with a
    stale `If-Match` gives `409`; `PUT` without it gives `200` and a
    `revision` in the JSON.
  - `test_put_config_invalid_lists_problems`: `422` with a `problems` list.
  - `test_get_config_has_etag`.
- [ ] **Step 2:** Run `cd server && .venv/bin/pytest tests/test_service.py tests/test_api.py -q`.
  Expected: the new tests FAIL with `ModuleNotFoundError: myharmony.config.service`
  or an assertion; the old tests that expect `204` from `PUT /api/config`
  FAIL until they're updated to `200`.
- [ ] **Step 3:** Implement `validate_raw`, `edit.py` (except `summarize`),
  `service.py` and the `app.py` changes. Update the existing `PUT /api/config`
  tests to expect `200`.
- [ ] **Step 4:** Run `.venv/bin/pytest -q && .venv/bin/ruff check .`.
  Expected: all pass, ruff clean.
- [ ] **Step 5:** Commit `feat(config): ConfigService with revisions, diff and conflict checks`.

### Task 2: Change summaries

**Files:**
- Modify: `server/src/myharmony/config/edit.py`
- Test: `server/tests/test_edit.py`

**Interfaces:**
- Produces: `summarize(before: Config, after: Config) -> str`. It returns the
  parts below joined by `"; "`, or `"no change"`. The order is activities
  (sorted by id), then devices (sorted), then global buttons (sorted), then
  off steps.
- Exact parts:
  - `activity '<id>' added`
  - `activity '<id>' removed`
  - `activity '<id>' changed (<fields>)`, where fields are the changed
    top-level Activity fields in model order, comma-separated (e.g.
    `name, roles`)
  - `device '<id>' added`, `device '<id>' removed`, and
    `device '<id>' changed (<fields>)`
  - `global button '<b>' set to '<target>'`
  - `global button '<b>' removed`
  - `off steps changed`
- `ConfigService.write` uses `summarize` when `summary` is `None`.

- [ ] **Step 1: Write the failing tests** (`test_edit.py`), each asserting
  the exact string:
  - `test_summary_activity_added`
  - `test_summary_activity_changed_lists_fields` (`"activity 'watch_appletv' changed (name, roles)"`)
  - `test_summary_device_and_global_button`
    (`"device 'tv' changed (inputs); global button 'Off' set to 'play_ps5'"`)
  - `test_summary_no_change`
  - `test_summary_off_steps`
- [ ] **Step 2:** Run `.venv/bin/pytest tests/test_edit.py -q`.
  Expected: FAIL with `ImportError: summarize`.
- [ ] **Step 3:** Implement it by comparing `model_dump()` per id and per
  field.
- [ ] **Step 4:** Run `.venv/bin/pytest -q`. Expected: all pass. The service
  test for no-op still says `"no change"`.
- [ ] **Step 5:** Commit `feat(config): plain-language change summaries`.

### Task 3: History, restore and undo

**Files:**
- Create: `server/src/myharmony/config/history.py`
- Modify: `server/src/myharmony/config/service.py`
- Create: `server/src/myharmony/api/edit_routes.py` (history routes first)
- Modify: `server/src/myharmony/api/app.py`. Wire up `History`, call
  `add_edit_routes`, and route the Harmony import's `apply=true` through
  `service.write` with source `import` and summary `"imported Harmony setup"`.
- Modify: `web/src/lib/api.ts`, which sends `'x-myharmony-source': 'web'` in
  `request()` headers.
- Test: `server/tests/test_history.py`, `server/tests/test_edit_api.py`, and
  `web/test/api.test.ts`.

**Interfaces:**
- Produces (in `history.py`):
  - `class HistoryEntry(BaseModel)` with fields `seq: int`, `revision: str`,
    `time: str`, `summary: str`, `source: str`, `undoes: int | None = None`.
  - `class History` with:
    - `__init__(self, directory: Path, keep: int = 100)`
    - `entries() -> list[HistoryEntry]` (oldest first; a missing or corrupt
      `index.json` gives `[]`)
    - `record(config: Config, *, summary: str, source: str, undoes: int | None = None, before: Config | None = None) -> HistoryEntry`.
      When the history is empty and `before` is given, it first records
      `before` with `source="initial"` and
      `summary="version before the first recorded change"`.
    - `load(seq: int) -> Config`, which raises `KeyError` if unknown
    - `undo_target() -> tuple[HistoryEntry, HistoryEntry] | None`, returning
      the entry to undo and its predecessor. It follows the spec: the newest
      entry with `undoes is None` and not in `{e.undoes}`, plus the entry
      just before it in the list. It returns `None` when there's no such
      entry or no predecessor.
  - The index and YAML files are written with `atomic_write_text`.
  - Trimming deletes the oldest files beyond `keep`.
- `ConfigService.write` gains `force_record: bool = False` (used by undo) and
  `undoes: int | None = None`.
  - After saving, it calls `history.record(...)` inside `try`. If that fails,
    it sets `result.history_error = str(e)` and logs it.
  - `source` is normalised: anything not in `{"api", "web", "import", "mcp"}`
    becomes `"api"`. Restore and undo pass `"restore"` internally.
- Produces (in `edit_routes.py`):
  - `add_edit_routes(app: FastAPI, service: ConfigService, auth: list) -> None`
  - helper `write_params(request) -> dict` (`if_match`, `source`, `dry_run`
    from the query)
- Routes:

  | Route | Returns |
  |---|---|
  | `GET /api/history` | `{"entries": [...newest first, each + "current": bool]}` |
  | `GET /api/history/{seq}` | YAML text |
  | `POST /api/history/{seq}/restore` | `WriteResult`, with summary `restored version from <time>` |
  | `POST /api/history/undo` | `WriteResult`, with summary `undid: <summary>` and `force_record=True`. When there's no target: `409`, `"nothing to undo"`. |

  The literal `undo` route must be registered before `{seq}`.

- [ ] **Step 1: Write the failing tests.**
  - `test_history.py`:
    - `test_first_record_stores_version_before`: two entries, sources
      `initial` and `api`.
    - `test_keeps_newest_100`: after 105 records, 100 entries remain and the
      oldest files are deleted.
    - `test_corrupt_index_starts_fresh`
    - `test_undo_target_walks_back`: A(1), B(2), C(3), then an undo entry
      (4, undoes 3). `undo_target()` returns `(2, 1)`.
    - `test_undo_target_none_when_only_initial`
  - `test_edit_api.py`, against `create_app` with `httpx.ASGITransport`
    (reuse the `test_api.py` fixtures pattern):
    - `test_saves_are_recorded_with_source`: `X-Myharmony-Source: mcp` is
      recorded as `mcp`, and an unknown value is recorded as `api`.
    - `test_undo_twice_walks_back`: edit name to X, edit name to Y, undo
      gives X, undo gives the original.
    - `test_undo_nothing_left_is_409`
    - `test_restore_creates_new_entry`
    - `test_undo_to_identical_content_still_advances`
    - `test_import_apply_is_recorded`
    - `test_dry_run_records_nothing`
    - `test_history_write_failure_does_not_block_save`: make the history
      directory a file. The response is `200`, `saved` is true, and
      `history_error` is set.
  - `web/test/api.test.ts`:
    - `test('every request says it comes from the web app')`: mock `fetch`
      and assert the header.
- [ ] **Step 2:** Run `.venv/bin/pytest tests/test_history.py tests/test_edit_api.py -q`
  and `cd ../web && npx vitest run test/api.test.ts`.
  Expected: FAIL (module missing; header absent).
- [ ] **Step 3:** Implement it.
- [ ] **Step 4:** Run `.venv/bin/pytest -q && .venv/bin/ruff check .` and
  `cd ../web && npm run check && npx vitest run`. Expected: all pass.
- [ ] **Step 5:** Commit `feat(config): history, restore and step-by-step undo`.

### Task 4: Activity endpoints

**Files:**
- Create: `server/src/myharmony/ids.py`. Move `slug()` here from
  `importer/harmony.py`, and re-export it from the importer so its tests are
  unchanged. Add `ID_PATTERN = re.compile(r"^[a-z0-9_]+$")`.
- Modify: `server/src/myharmony/api/edit_routes.py`
- Test: `server/tests/test_edit_api.py`

**Interfaces:**
- Routes (every write takes `?dry_run`, `If-Match` and the source header,
  and returns a `WriteResult`):

  | Route | Behaviour |
  |---|---|
  | `GET /api/activities/{id}` | `{"id", "activity": <model_dump(mode="json")>, "check": <check_data(cfg, only=id) activity>, "revision"}`; `404` if unknown |
  | `PUT /api/activities/{id}` | Body: a full Activity. Honours `If-None-Match: *` (`409`, `"activity '<id>' already exists"`). An id that fails `ID_PATTERN` gives `422` `"invalid id"`; the id `off` gives the existing reserved-id problem. |
  | `PATCH /api/activities/{id}` | Body: a dict whose keys must be Activity field names (an unknown key gives `422`, `"unknown field '<k>'"`). Each key replaces that field. `404` if unknown. |
  | `DELETE /api/activities/{id}` | Removes it and every global button targeting it. Adds the note `"global button '<b>' removed"` for each. `404` if unknown. |

  - Body validation errors come through `validate_raw`, so they're `422`
    with problems, never `500`.
  - Deleting the running activity relies on `executor.reload` clearing
    `current_activity`. No device is commanded.

- [ ] **Step 1: Write the failing tests:**
  - `test_create_activity_then_get`
  - `test_create_existing_with_if_none_match_is_409`
  - `test_put_invalid_id_is_422`
  - `test_put_off_id_is_422`
  - `test_patch_replaces_only_given_fields` (roles changed, devices kept)
  - `test_patch_unknown_field_is_422`
  - `test_patch_wrong_type_is_422` (`roles: "x"`)
  - `test_delete_removes_global_buttons_and_notes_them`
  - `test_delete_running_activity_clears_current_and_sends_nothing`: start
    the activity first, then reset `driver.sent`. After the delete,
    `driver.sent == []` and `GET /api/state` shows
    `current_activity is None`.
  - `test_activity_dry_run_returns_switch_plan`:
    `affected_activities["netflix"]["from_off"]` is non-empty and nothing is
    saved.
- [ ] **Step 2:** Run `.venv/bin/pytest tests/test_edit_api.py -q`.
  Expected: the new tests FAIL with `404` (the catch-all route).
- [ ] **Step 3:** Implement the `ids.py` move and the routes. Register them
  before the `/api/{rest:path}` catch-all, by calling `add_edit_routes`
  before that route is declared in `app.py`.
- [ ] **Step 4:** Run `.venv/bin/pytest -q && .venv/bin/ruff check .`.
  Expected: all pass.
- [ ] **Step 5:** Commit `feat(api): create, change and delete activities`.

### Task 5: Device, global-button, off-step and describe endpoints

**Files:**
- Modify: `server/src/myharmony/api/edit_routes.py`
- Test: `server/tests/test_edit_api.py`

**Interfaces:**
- Routes:

  | Route | Behaviour |
  |---|---|
  | `GET /api/devices` | `{"devices": [{id, name, drivers, inputs: [names], commands: [names], power: {on, off, toggle, warmup_ms, always_on}, used_by: [activity ids]}], "revision"}` |
  | `GET /api/devices/{id}` | The same entry, plus `command_mappings` (the full dict) |
  | `PUT /api/devices/{id}` | Same rules as `PUT` for activities |
  | `PATCH /api/devices/{id}` | Same rules as `PATCH` for activities, except `commands` merges by name, and a value of `null` deletes that command |
  | `DELETE /api/devices/{id}` | Refused with `422` when the device is used anywhere |
  | `PUT /api/global-buttons/{button}` | Body `{"target": str}` |
  | `DELETE /api/global-buttons/{button}` | `404` if not set |
  | `GET /api/global-buttons` | `{"global_buttons": {...}}` |
  | `PUT /api/off-steps` | Body: a list of steps |
  | `GET /api/buttons` | `{"buttons": BUTTONS, "roles": ROLE_BUTTONS}`, both as JSON lists or dicts |

  - `used_by` covers activity devices, roles, on_start and button steps.
  - The `DELETE /api/devices/{id}` refusal problems read
    `"device '<id>' is used by <where>"`. `<where>` is an activity id with
    the part (`devices`, `role volume`, `button 'Menu'`, `on_start`), or
    `off_steps`.
  - Unknown buttons and targets are caught by `validate_raw`.

- [ ] **Step 1: Write the failing tests:**
  - `test_devices_list_has_no_payloads`: no `"fake"` key anywhere in the
    response.
  - `test_device_detail_has_mappings`
  - `test_patch_device_inputs_keeps_commands`
  - `test_patch_device_commands_merges_and_null_deletes`
  - `test_delete_device_in_use_refused_names_activity`
  - `test_delete_device_used_in_off_steps_refused`
  - `test_delete_unused_device`
  - `test_set_and_remove_global_button`
  - `test_global_button_unknown_target_is_422`
  - `test_put_off_steps`
  - `test_buttons_lists_roles`
- [ ] **Step 2:** Run `.venv/bin/pytest tests/test_edit_api.py -q`.
  Expected: the new tests FAIL with `404`.
- [ ] **Step 3:** Implement the routes.
- [ ] **Step 4:** Run `.venv/bin/pytest -q && .venv/bin/ruff check .`.
  Expected: all pass.
- [ ] **Step 5:** Commit `feat(api): devices, global buttons, off steps and button reference`.

### Task 6: The MCP server

**Files:**
- Modify: `server/pyproject.toml`
  - extra `mcp = ["mcp>=2.4,<3", "httpx>=0.27"]`
  - add `"mcp>=2.4,<3"` to `dev`, so CI tests it
  - `[project.scripts] myharmony-mcp = "myharmony.mcp_server:main"`
- Create: `server/src/myharmony/mcp_server.py`
- Test: `server/tests/test_mcp_server.py`

**Interfaces:**
- `class Api`:
  - `__init__(self, client: httpx.AsyncClient)`. The client already carries
    `base_url`, `Authorization: Bearer` and `X-Myharmony-Source: mcp`.
  - It remembers `revision: str | None` from every response's `ETag` or
    `revision`.
  - `async def call(method, path, *, json=None, params=None, write=False) -> Any`.
    When `write` is set and a revision is known, it sends `If-Match`.
  - Errors are raised as `ToolError` (`from mcp.server.mcpserver.exceptions`)
    with plain text:
    - `422` lists the problems, one per line;
    - `409` gives "The setup changed since I last read it (now revision X).
      Read it again with describe_setup and re-plan." and clears the
      remembered revision;
    - `401` gives "The server refused the secret. Check MYHARMONY_SECRET_FILE.";
    - a connect error gives "Cannot reach the myharmony server at
      <base_url>. Check MYHARMONY_URL and that the server is running."
  - Error text never includes the secret.
- `def build_server(api: Api) -> MCPServer`, registering these tools (async,
  parameters typed for schema generation):
  - `describe_setup()`
    - Composes `GET /api/devices`, `GET /api/activities`,
      `GET /api/global-buttons`, `GET /api/buttons` and `GET /api/remote`.
    - Returns `{simulate, revision, devices, activities, global_buttons,
      roles, buttons}`.
    - Never calls `/api/devices/{id}`.
  - `get_activity(id: str)`
  - `save_activity(mode: Literal["create","update"], name: str, id: str | None = None, devices: dict | None = None, roles: dict | None = None, on_start: list | None = None, buttons: dict | None = None, dry_run: bool = False)`
    - `create`: id defaults to `slug(name)`; sends `PUT` with
      `If-None-Match: *` and a full body of the fields given.
    - `update`: id is required; sends `PATCH` with only the non-None fields
      plus `name`.
    - The result includes `"id"`.
  - `delete_activity(id: str, dry_run: bool = False)`
  - `save_device(id: str, name: str | None = None, inputs: dict | None = None, power: dict | None = None, drivers: list | None = None, dry_run: bool = False)`.
    There is no commands parameter.
  - `set_global_button(button: str, target: str | None)`. `None` deletes.
  - `set_off_steps(steps: list)`
  - `check(activity: str | None = None)`
  - `history()`
  - `undo(dry_run: bool = False)`
  - `restore(seq: int)`
  - `start_activity(id: str)` and `press_button(name: str)`. Their
    descriptions begin "Controls real devices (unless the server is in
    simulation mode)". They use
    `ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)`.
  - All other write tools use `openWorldHint=False`. Read tools use
    `readOnlyHint=True`.
- The `INSTRUCTIONS` constant (the MCP `instructions` field) covers the
  model and the working pattern from the spec:
  - call `describe_setup` first;
  - save directly, then report the summary and offer undo;
  - dry-run first only when the request is ambiguous or deletes something;
  - renames keep ids;
  - `create` refuses existing ids, so ask the owner;
  - say plainly that opening apps such as Netflix isn't possible yet (it
    needs the Apple TV network driver);
  - never use `start_activity`/`press_button` unless the owner asks to try
    something.
- `def main() -> None`:
  - Reads `MYHARMONY_URL` (required) and `MYHARMONY_SECRET_FILE` (required;
    the file content is stripped).
  - When either is missing, writes one line to stderr and exits with code 2.
  - Otherwise builds the client and runs `server.run("stdio")`.

- [ ] **Step 1: Write the failing tests** (`test_mcp_server.py`):
  - Fixture: `create_app` over the basic config in `tmp_path`, wrapped in
    `httpx.AsyncClient(transport=ASGITransport(app), base_url="http://t", headers={auth, source})`,
    plus `Api` and `build_server`.
  - Tools are invoked through `await server.call_tool(name, args)`.
  - Tests:
    - `test_tools_listed` (the exact set of 13 names)
    - `test_describe_setup_has_no_payloads_and_reports_simulate`
    - `test_create_netflix_activity`: create with name "Netflix", the
      watch_appletv devices and the roles. The result id is `netflix`, the
      summary is `"activity 'netflix' added"`, and `GET /api/history` shows
      source `mcp`.
    - `test_create_existing_name_reports_conflict`: a `ToolError` whose text
      contains "already exists".
    - `test_update_sends_if_match_and_conflict_is_explained`: change the
      config behind the API's back with a direct client, then `save_activity`
      update raises a `ToolError` containing "changed since I last read it".
    - `test_invalid_change_lists_problems`
    - `test_undo_tool`
    - `test_wrong_secret_message_has_no_secret`
    - `test_main_without_env_exits_2` (monkeypatch env, `pytest.raises(SystemExit)`
      with code 2)
- [ ] **Step 2:** Install with `.venv/bin/pip install -e '.[dev,mcp]'`, then
  run `.venv/bin/pytest tests/test_mcp_server.py -q`.
  Expected: FAIL with `ModuleNotFoundError: myharmony.mcp_server`.
- [ ] **Step 3:** Implement it.
- [ ] **Step 4:** Run `.venv/bin/pytest -q && .venv/bin/ruff check . && .venv/bin/pip-audit`.
  Expected: all pass, no known vulnerabilities.
- [ ] **Step 5:** Commit `feat(mcp): local MCP server for configuring by conversation`.

### Task 7: Launcher, docs and CI

**Files:**
- Create: `.mcp.json`

  ```json
  {"mcpServers": {"myharmony": {
    "command": "${MYHARMONY_MCP:-server/.venv/bin/myharmony-mcp}",
    "env": {"MYHARMONY_URL": "${MYHARMONY_URL}", "MYHARMONY_SECRET_FILE": "${MYHARMONY_SECRET_FILE}"}}}}
  ```
- Modify: `README.md`, adding a "Configure by talking to Claude" section:
  - install with `pip install -e 'server[mcp]'`;
  - set `MYHARMONY_URL=<server-url>` and
    `MYHARMONY_SECRET_FILE=<path outside the repo>`;
  - approve the project MCP server in Claude Code;
  - example requests;
  - the warning about `start_activity`/`press_button` permissions;
  - the curl equivalents (`curl -H "Authorization: Bearer $(cat <secret-file>)" <server-url>/api/devices`).
- Modify: `.github/workflows/checks.yml` so the server install line uses
  `.[dev]`, which now includes mcp.
- Test: a manual check on the Mac against the simulation demo.

- [ ] **Step 1:** Validate `.mcp.json` with
  `python3 -c "import json;json.load(open('.mcp.json'))"`.
  Expected: no output.
- [ ] **Step 2:** Run
  `MYHARMONY_URL=http://127.0.0.1:8080 MYHARMONY_SECRET_FILE=<demo secret> server/.venv/bin/myharmony-mcp < /dev/null`.
  Expected: it exits cleanly at EOF on stdin, with no traceback.
- [ ] **Step 3:** Restart the simulation demo on the new code, using a fresh
  scratchpad copy of its config. Drive the MCP tools against it with a short
  scratchpad script using `mcp.client` over stdio: `describe_setup`, then
  `save_activity` create "Netflix", `history`, and `undo`.
  Expected: the activity appears in `GET /api/activities`, then is gone after
  undo. The owner's own conversational test in Claude Code comes after the
  merge and is optional.
- [ ] **Step 4:** Grep the new and changed files for LAN details:
  `git grep` for LAN addresses, the home domain and the owner's email (the
  patterns themselves stay out of the repo).
  Expected: no hits.
- [ ] **Step 5:** Commit `docs: configure myharmony by talking to Claude`.
