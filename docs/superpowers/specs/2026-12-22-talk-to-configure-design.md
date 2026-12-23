# Talk to Claude to configure myharmony: design

Status: draft for owner review (2026-12-22)

## Intent and why

The owner doesn't want to write YAML or any other configuration by hand.
They want to tell Claude what they want, for example *"Create an activity
called 'netflix' that uses the Apple TV to show Netflix on the TV"*. Claude
should then make the change, explain it in plain words, and let the owner try
it or undo it.

Claude Code runs on the owner's Mac. The myharmony server runs either on the
same Mac (demo and simulation mode) or on the home k3s cluster (later). Claude
reaches it the same way in both cases, over its HTTP API with the server
secret.

Success means the owner can ask for these, and each one just happens:
- add, change, rename or delete an activity;
- change which device answers volume, channel or navigation buttons in an
  activity;
- add a button sequence or a startup step;
- assign a global button (e.g. the Off button);
- change a device's inputs, power behaviour or warm-up time.

Each change goes through the server's existing validation, so the setup
can never be left broken. The owner can undo any change.

## Goals

1. **Server endpoints for focused changes**, usable from curl as well as from
   Claude, covering activities, devices, global buttons and off steps.
2. **Preview before save** on every write. The preview returns the problems
   it found, a readable diff, and (for activities) the switching plan that
   `check` already produces.
3. **History and undo.** Every saved change is recorded, whether it came from
   the API, the web app or a Harmony import. Any earlier version can be
   restored.
4. **No lost updates.** A save made against an outdated version of the setup
   is refused, not silently merged.
5. **A small local MCP server** in this repo. Claude Code starts it on the Mac.
   It turns the endpoints into tools with short descriptions of the setup
   model, so Claude can describe devices, build activities and explain them
   without reading YAML.

## Non-goals

- **Opening apps such as Netflix on the Apple TV.** That needs the Apple TV
  network driver (pyatv), which is a separate project.
  - Until it exists, Claude builds the activity (TV on, AVR on the Apple TV
    input, Apple TV on, roles set) and says plainly that it can't open the
    Netflix app yet.
  - When that driver adds commands like `app:com.netflix.Netflix`, they show
    up through `describe devices` with no change to this design.
  - Faking app launches with Home + arrow-key sequences is out of scope.
- **Learning new IR codes.** That needs the IR receiver hardware (Plan 2).
  Claude can only use commands a device already has, from the Harmony import
  or added later.
- **Web app screens** for history and undo. The web app's saves get recorded
  in history, but the UI shows nothing new.
- **Any network exposure** beyond what the server already has. That means no
  new port, no new cluster namespace or ingress, and no cloud relay.
- **A chat box inside the web app.** Claude Code on the Mac is the interface.

## Anti-goals (it works, but it failed)

- **A change that leaves the setup invalid or half-written.** Every write is
  validated in full and saved atomically, or not saved at all.
- **Claude commanding real devices as a side effect of configuring.**
  Configuration tools never send anything to a device.
- **A change the owner can't see or reverse.** Every save reports what changed
  and is undoable.
- **Secrets or home-network details in the repo.** The server URL and secret
  come from the owner's environment, never from committed files.

## Constraints

- **Auth.** Same as every `/api` route: `Authorization: Bearer <secret>` or
  the session cookie. The CSRF rule stays: a Bearer token passes, and a
  cross-site cookie write is refused.
- **Validation.** It all lives on the server, in `Config.problems()` and the
  pydantic model. The MCP server has no rules of its own.
- **Device writes.** Starting activities and pressing buttons commands real
  devices once real drivers exist. The owner must confirm the timing of any
  real-device write, so these are separate tools that Claude Code asks
  permission for (see below).
- **Placeholders.** Public repo rules apply: examples use `<server-url>` and
  `<secret>`, never LAN addresses or the owner's domain.
- **Owner data.** `backup/` stays git-ignored and nothing from it goes into
  tests or docs.
- **Stack.** Python 3.14, FastAPI and pydantic 2, the existing test setup
  (pytest, ruff, pip-audit in CI), and the branch, PR and protection rules.

## Approaches considered

- **A. Server endpoints plus a local MCP server (chosen by the owner).**
  - Focused change, preview, history and describe endpoints go on the server.
  - A thin MCP server on the Mac maps them to tools.
  - curl benefits too, validation stays in one place, and conflicts are
    detected on the server.
  - Cost: two pieces to keep in step.
- **B. Local MCP server only.**
  - It downloads the whole YAML, edits it on the Mac and uploads it.
  - Faster to build, but curl gets nothing, and the editing rules live on the
    Mac.
  - A concurrent save from the web app would be silently overwritten.
- **C. No MCP server.**
  - Claude edits raw YAML through the existing `GET`/`PUT /api/config`.
  - Almost nothing to build, but more mistakes and worse explanations.
  - Contrary to "it just happens".

## Design

### Revisions (no lost updates)

- **Definition.** The setup's revision is the first 16 hex digits of the
  SHA-256 of its saved YAML text (`dump_config_yaml`).
- **Where it's sent.** Every response that returns setup data carries it,
  both as an `ETag` header and in the JSON body as `revision`.
- **Checking.** Every write accepts an optional `If-Match: <revision>`
  (and `PUT` also accepts `If-None-Match: *`, meaning create only). If it
  doesn't match the current revision, the reply is `409` with the current
  revision, and nothing is saved.
  - The MCP server always sends `If-Match`.
  - curl users and the existing web app may leave it out, and get
    last-write-wins as today.
  - *My call:* optional, so the web app and plain curl keep working
    unchanged.
- **Serialisation.** Writes are serialised with one asyncio lock, so the
  check, save and reload happen as one step.

### Write endpoints

All of these are under `/api` and use the existing auth. Bodies are JSON in
the same shape as the YAML model, with step `kind` optional as it is today.

| Method and path | Does |
|---|---|
| `PUT /api/activities/{id}` | Create or replace one activity |
| `PATCH /api/activities/{id}` | Change some fields of an activity: `name`, `devices`, `roles`, `on_start`, `buttons`. Each given top-level field replaces that field. |
| `DELETE /api/activities/{id}` | Delete an activity. Global buttons pointing at it are removed too, and the response lists them. If it is the running activity, the current activity is cleared and the device states are kept. Nothing is sent to any device. |
| `PUT /api/devices/{id}`, `PATCH /api/devices/{id}` | Same for a device (name, inputs, power, drivers, commands), with one exception: a PATCH that includes `commands` **merges by command name**. Commands sent with a value are added or replaced, commands sent as `null` are removed, and the others stay as they are. *My call:* a PATCH that only sends inputs or power can then never wipe IR codes. |
| `DELETE /api/devices/{id}` | Refused (`422`) while any activity, role, step or global button uses the device. The problems list says where. |
| `PUT /api/global-buttons/{button}` | Body `{"target": "<activity id>" or "off"}` |
| `DELETE /api/global-buttons/{button}` | Remove a global button |
| `PUT /api/off-steps` | Body: a list of steps |
| `PUT /api/config` (existing) | Unchanged behaviour. Now also recorded in history and honours `If-Match`. |
| `POST /api/import/harmony?apply=true` (existing) | Now also recorded in history |

**Rules for every write:**
- `?dry_run=true` checks and previews but saves nothing.
- A write that changes nothing (same revision) is not saved and not recorded
  in history. It replies `200` with `"saved": false, "summary": "no change"`.
- The change is applied to a copy of the current setup, and the whole setup
  is validated.
- If it's invalid: `422` with `{"problems": [ ... ]}`, one entry per problem
  (the same text as `Config.problems()`). Nothing is saved.
- If it's valid and not a dry run: save atomically, record in history,
  reload the executor, and reply `200`.

**Response body for every successful write (and dry run):**

```json
{
  "saved": true,
  "revision": "…",
  "previous_revision": "…",
  "summary": "activity 'netflix' added",
  "diff": "--- before\n+++ after\n@@ …",
  "affected_activities": {
    "netflix": { "check data for this activity, as /api/check gives it" }
  }
}
```

- `diff` is a unified diff of the YAML.
- `summary` is generated by the server from what changed, for example
  "activity 'netflix' added", "device 'tv': input 'hdmi3' added" or
  "global button 'Off' removed".
- `affected_activities` holds the activities the change touches. When a
  device changes, that means every activity that uses it.

**Renaming:** changing an activity's or device's `name` changes only the
label. Ids never change; there is no id-rename operation. *My call:* ids are
internal, the owner only sees names, and an id change would have to fix every
reference (global buttons, the current activity, later the ESP32). The MCP
instructions say a rename keeps the id.

**Editing the running activity:** a change to the running activity, or to a
device it uses, takes effect the next time it starts or is fixed. Saving never
sends anything to a device.

**Activity ids:**
- An id in the path must match `^[a-z0-9_]+$`, and `off` stays reserved.
- *My call:* the MCP tool lets Claude pass just a name. It then derives the
  id with the importer's `slug()` (moved to a shared place) and says which id
  it used.

### Read and describe endpoints

| Method and path | Returns |
|---|---|
| `GET /api/devices` | For each device: `id`, `name`, `drivers`, `inputs` (names), `commands` (names only, no IR payloads), `power` (on/off/toggle command names, warm-up, `always_on`), and `used_by` (activity ids) |
| `GET /api/devices/{id}` | The same for one device, plus the full command mappings (IR codes, IP commands). This is the only endpoint that returns payloads. The MCP tools never request it. *My call:* Claude never needs payloads. |
| `GET /api/activities/{id}` | The full activity, plus its check data |
| `GET /api/global-buttons` | The map of global buttons |
| `GET /api/buttons` | The known button names (`BUTTONS`), the role names, and which buttons each role covers (`ROLE_BUTTONS`), so Claude can explain routing |

`GET /api/activities` and `GET /api/config` stay as they are, and gain
`revision`.

### History and undo

**Storage:**
- Stored next to the config file, in `<config-file>.history/`.
- One YAML file per saved version, named by its sequence number, plus
  `index.json` with these fields per entry: `seq` (an increasing integer, the
  entry's id), `revision`, `time` (UTC ISO-8601), `summary`, `source`, and
  `undoes` (the `seq` an undo reverted, or null).
- Revisions can repeat, for example after a restore or after A→B→A edits, so
  history is always addressed by `seq`, never by revision.
- `source` is one of `api`, `web`, `import`, `restore`, or `mcp`. It comes
  from an `X-Myharmony-Source` header; the default is `api`. The web app's
  config editor and its Harmony import start sending `web`; that is a
  one-line change to its API client and not new UI.
- The 100 most recent versions are kept.
- *My call:* 100 versions. The files are a few kB each.

**First save:**
- The first save also stores the version before it, so the very first change
  can be undone too.

**Endpoints:**

| Method and path | Does |
|---|---|
| `GET /api/history` | Newest first: `seq`, `revision`, `time`, `summary`, `source`, `undoes`, and whether it is current (the newest entry) |
| `GET /api/history/{seq}` | That version's YAML |
| `POST /api/history/{seq}/restore` | Saves that version as a new entry (`source: restore`, summary "restored version from <time>"), honours `If-Match`, and returns the same response as any write. Restoring never deletes history. |
| `POST /api/history/undo` | Steps back one change (below). Honours `If-Match`, `?dry_run=true`, and the same response as any write. `409` with "nothing to undo" when there's nothing left. |

**Undo walks back**, like undo in an editor, rather than toggling between
two versions:
- The server finds the newest entry that is neither an undo nor already
  undone, and restores the version saved just before it.
- The new entry gets `source: restore`, `undoes: <that seq>` and the summary
  "undid: <its summary>".
- So repeated undos go back step by step. An ordinary save after undos starts
  fresh; there is no redo, but `restore` reaches any version.
- *My call:* it's what "undo that" means in conversation.

**Pieces:**
- History writes use the existing `atomic_write_text`.
- A failed history write does not block the save. It is logged and reported
  as `"history_error"` in the response.
  - *My call:* the setup the owner asked for matters more than its record.

### The MCP server

**Packaging:**
- A Python module `myharmony.mcp` in the same package.
- Optional dependency group `mcp`, using the official `mcp` SDK (FastMCP).
- Script entry point `myharmony-mcp`.
- It talks to the server only over HTTP, using `httpx`, and imports nothing
  from the engine.
- *My call:* same package and CI, and no second language or toolchain.

**Startup and secrets:**
- Claude Code starts it over stdio.
- A committed `.mcp.json` at the repo root names the command and reads
  `MYHARMONY_URL` and `MYHARMONY_SECRET_FILE` from the owner's environment
  through Claude Code's `${VAR}` expansion. The secret file lives outside the
  repo.
- The README explains how to set the two variables for the local demo and for
  the cluster server.

**Tools (configuration):** none of these send anything to a device.

| Tool | Maps to |
|---|---|
| `describe_setup` | Devices (as `GET /api/devices`), activities with names, global buttons, roles and buttons, current revision. One call gives Claude the whole picture. |
| `get_activity` | `GET /api/activities/{id}` |
| `save_activity` | Takes `mode` (`create` or `update`), `name`, optional `id`, the fields, and `dry_run`. `create` uses `PUT` with `If-None-Match: *`; if the id is already taken the server replies `409`, and Claude asks the owner whether to change the existing activity or pick another name. `update` uses `PATCH`. *My call:* never replace an activity nobody asked to replace. |
| `delete_activity` | `DELETE /api/activities/{id}` (with `dry_run`) |
| `save_device` | `PATCH /api/devices/{id}` (with `dry_run`). Name, inputs, power and drivers only; it has no `commands` parameter, since Claude never sees the payloads. |
| `set_global_button` | `PUT`/`DELETE /api/global-buttons/{button}` |
| `set_off_steps` | `PUT /api/off-steps` |
| `check` | `GET /api/check`, optionally for one activity |
| `history` | `GET /api/history` |
| `undo` | `POST /api/history/undo` |
| `restore` | `POST /api/history/{seq}/restore` |

**Tools (trying it out):** these do command devices.

| Tool | Maps to |
|---|---|
| `start_activity` | `POST /api/activities/{id}/start` (`off` for everything off) |
| `press_button` | `POST /api/buttons/{name}` |

They're separate tools, and their descriptions say they control real devices
unless the server is in simulation mode. Claude Code asks permission per
tool, and the README advises not to allow these permanently. `describe_setup`
reports whether the server is in simulation mode.

**Revision tracking:**
- The MCP server remembers the last revision it saw, and sends it as
  `If-Match` on every write.
- On `409` it re-reads the setup and reports, in words, that the setup
  changed meanwhile. Claude then re-plans; it never retries blindly.

**Instructions:**
- The server's instructions text (the MCP `instructions` field) briefly
  explains the setup model:
  - devices, inputs and power;
  - activities as target states;
  - roles route button groups to a device;
  - button sequences, delays and waits;
  - global buttons and the reserved id `off`.
- And the working pattern:
  - call `describe_setup` first;
  - save and report the summary;
  - offer undo;
  - say plainly when something isn't possible (e.g. opening apps).
- *My call:* **Claude saves without asking first**, because every change is
  validated, shown and undoable. That's the "it just happens" the owner
  asked for. It still previews first (`dry_run`) when a request is ambiguous
  or deletes something.

**Errors:**
- `422` problems are passed through as a readable list.
- An unreachable server or a wrong secret gives one clear sentence naming the
  variable to check, and never prints the secret.

### Worked example

> "Create an activity called netflix that uses the Apple TV to show Netflix
> on the TV"

1. Claude calls `describe_setup`. It finds the devices `tv`, `denon` and
   `appletv`, sees that the Denon input for the Apple TV is called
   `media_player`, and sees an existing `watch_appletv` activity.
2. Claude calls `save_activity` with these values:
   - name "Netflix";
   - devices: `tv` on, input `hdmi2`; `denon` on, input `media_player`;
     `appletv` on;
   - roles: volume `denon`, navigation and transport `appletv`.
3. The server validates and saves it. It returns the summary, the diff and
   the switching plan, e.g. "from Off: TV on, Denon on, Denon input Media
   Player, Apple TV on".
4. Claude tells the owner what was created, says it's the same as "Watch
   Apple TV" today, and says it can't open the Netflix app yet: that needs
   the Apple TV network driver. It offers "try it" (the start_activity
   permission) and "undo".

## Testing

**Server (pytest):**
- Each endpoint has a happy-path test, a dry-run test (nothing saved, nothing
  in history) and a validation-failure test (`422` problems, file
  unchanged).
- `If-Match` conflicts return `409`.
- The delete rules:
  - global buttons are removed when their activity goes;
  - deleting a device that is in use is refused.
- History:
  - the first save records the version before it;
  - repeated undos walk back step by step; undo with nothing left returns `409`;
  - a save that changes nothing is not recorded;
  - trimming keeps 100 versions;
  - restore creates a new entry;
  - web, import and PUT saves are all recorded.
- `GET /api/devices` never includes payloads; a device PATCH without
  `commands` keeps them; a `commands` PATCH merges by name, and `null` removes.
- Deleting the running activity clears the current activity and sends
  nothing.

**MCP server (pytest):**
- Each tool is run against the FastAPI app through an in-process `httpx`
  transport. This checks that the HTTP calls are right, `If-Match` is sent, a
  `409` is turned into words, and the secret never appears in any output.
- There's also a test that the tool list and descriptions load.

**Manual:**
- On the Mac against the simulation demo: ask for the Netflix activity, look
  at it in the web app, undo it.

## Left to the builder

- Exact module layout:
  - endpoint routers vs. one `app.py`;
  - a `config/edit.py` for applying changes and building the summary and
    diff;
  - `config/history.py`.
- Wording of summaries and tool descriptions, within the intent above.
- Whether `PATCH` bodies are pydantic models with all-optional fields, or
  dicts validated by applying them to a copy.
- How `describe_setup` trims its output for large setups. The owner's
  imported setup has about 10 devices and a handful of activities.
