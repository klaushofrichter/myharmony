# Remotes on screen, and loading the Harmony 550: design

Status: approved by the owner, 2027-01-01. Builds on `2026-12-15-myharmony-design.md`,
`2026-12-22-talk-to-configure-design.md` and `2026-12-31-ir-device-design.md`.
"My call" marks a decision the builder took.

## Intent

The owner wants to change what a remote does by looking at a picture of it: click a button,
say what it does, change the text on its screen. The same picture is also a remote: click a
button and the device reacts. The first real remote is a Harmony 550, whose setup service
Logitech has shut down. Other remotes and other AV devices follow later, added by the owner or
by other people's coding agents, so the specific solution must show the general way.

## Goals

1. The web app shows a picture of a remote. **Use**: a click does what the button does, sent
   by the server (infrared through the T-Embed). **Customize**: a click opens what the button
   does in an activity, and changes it.
2. One setup for the phone app and every remote. A change is made once.
3. The setup can be loaded onto a Harmony 550, and the page says when the 550 is out of date.
4. The LG, Denon and Apple TV get their infrared codes without the original remotes.
5. Adding a remote is adding a folder with data. A guide and a check tell an agent how, and
   what is missing.

## Non-goals (later steps)

- Receiving the Smart Control's radio, or the T-Embed listening to the 550.
- Network control of Denon, LG or PS5; Bluetooth for the Fire TV. The PS5's PlayStation button
  belongs here: no infrared code for it is known, but Remote Play over the network has one.
- Fire TV and Chromecast activities (the owner set them aside on 2027-01-01).
- Loading any other Harmony model. Themes, icons or languages on the 550.
- The 550's own Devices, Help, Sound and Picture screens: the loader fills them in itself.
- A drawing editor, or uploading photos in the app. Cluster deployment.

## Anti-goals

- A second, separate setup for the 550 that drifts away from the phone app.
- Writing to a remote without a backup of what was on it.
- Code written for the 550 in the page, the server's engine, or the model.
- Logitech artwork, photos of the owner's home, or GPL code inside the MIT parts.

## What the owner decided

- One shared setup.
- Remotes are described in files, not in code (approach A).
- It is made for the owner's setup first, but must be able to grow; other agents get guidance.
- The 550 may be written to ("nothing to lose"). Infrared from the T-Embed to real devices
  still happens only at a time the owner confirms.

## Approaches

- **A. Remotes as data, one generic page (chosen).** A folder per remote: a drawing, its
  buttons, and how it connects. Cost: a format to define and check.
- **B. A page for the 550, generalized later.** Quicker at first, mostly redone for the
  second remote.

To keep A honest, two remotes ship from the start: the Harmony 550, and the Smart Control's
remote, which has no screen and cannot be loaded.

## Measured facts (2027-01-01)

- Afterglow 0.3.0 (GPL-3.0, experimental support for the 550) built and wrote setups to the
  owner's 550 four times. Each was read back and was identical. Its LG, Denon and Apple TV
  codes work on the real devices.
- The public archive of Logitech's device database (CC0) has the signal timings of every
  command. `ir/codes.py` recognizes 65 of 65 commands of the LG OLED77CX, 122 of 122 of the
  Denon AVR-X2700H, and 16 of 19 of the Apple TV 4K. The other three fit `raw`.
- All sources enter the LG on HDMI 2. Denon inputs: Media Player = Apple TV, 8K = PS5,
  TV Audio = the LG's own apps.
- Afterglow can put several steps with waits on a button, on a screen entry and at the start of
  an activity (read in its code; single steps, and start steps, have been tried on the 550).
- The PS5's menus follow the LG's arrow, OK and Back codes over HDMI-CEC. The LG's Exit does
  nothing there. So on the PS5 activity, Menu, Exit and Back all send the LG's Back. Whether
  the PS5 sleeps when the Denon turns off 5 s after the LG is **being tested by the owner**.
- The 550's screen shows four entries per page, two by two, each with a key beside it; about
  9 characters of each fit. Two arrow keys below it turn the page. Power, Activities, Devices,
  Help, Glow, Sound, Picture and Clear cannot be assigned (Afterglow offers no function for them).

## Remote descriptions

`server/src/myharmony/remotes/<id>/` with `remote.json` and `drawing.svg`. Two folders:
`harmony-550` and `harmony-smart-control`.

`remote.json`:

| Field | Meaning |
|---|---|
| `schema` | `1` |
| `id`, `name` | the folder's name; "Harmony 550" |
| `buttons` | list of `{key, function, label}`; `key` is the id of a shape in the drawing |
| `fixed` | keys that cannot be assigned, `{key, does}` with `does` one of `off`, `activities`, `page-back`, `page-next`, `none` and a `label` |
| `screen` | `{columns, rows, chars, keys}`, or absent for a remote without a screen. `keys` are the keys beside the entries, in reading order; the 550 has 2 columns and 2 rows |
| `loader` | `{"kind": "afterglow", "profile": "harmony-550"}`, or absent |
| `notes` | what a user should know, one or two sentences |

- `function` is a name from the shared list in `buttons.py`. That list is what activities,
  roles and the phone app use, so "Menu" means the same on every remote. Two keys may not have
  the same function. The 550 needs four new names: `A`, `B`, `PageUp`, `PageDown`. Its keys
  "Prev" and "Enter" are `Back` and `Enter`. *My call:* the list stays in code. A new name is a
  one-line change, and the check says so; free names would let two remotes call one thing
  differently.
- **Drawings are our own**: simple SVG shapes drawn from a photo the owner takes, without
  logos. The photo is not committed. The 550's
  drawing exists (`drawing.svg`, 2027-01-01). Every assignable or fixed key is an element with
  `id="key-<key>"`; the screen area is `id="screen"`. Only plain shapes, paths, groups and text are
  allowed: no scripts, links, styles, images or event attributes. The check enforces this, since
  the page inserts the SVG into itself.
- **Check:** `python -m myharmony.remotes check [folder]` lists every problem in plain words:
  missing shapes, shapes without a button, unknown functions, forbidden SVG content. The test
  suite runs it over every folder, so a new remote is tested without writing a test.

## Setup model (all new fields are optional; `version` stays 1)

| Field | Meaning |
|---|---|
| `activities.<id>.short_name` | name on small screens; default is `name`, cut to fit |
| `activities.<id>.screen` | ordered list of `{label, steps}`: entries on the remote's screen while the activity runs. The phone app shows them too |
| `devices.<id>.power.off_delay_ms` | wait this long after the other devices before turning this one off; default 0 |
| `remotes.<id>.activities` | which activities the remote gets, in order, in the picture and when loaded; default is all |

- Labels and short names may be any length up to 40 characters. Too long for a remote is a
  warning, in the page as you type and in `check`, not an error: another remote may show more.
- What a button does stays in `activities.<id>.roles` and `.buttons`. There is no per-remote
  button table. *My call:* this is what "shared" means; if a remote ever needs its own, it is an
  addition.
- Off order: the planner sends power-off commands sorted by `off_delay_ms`, with a delay step for
  each difference. This applies when turning everything off and when switching activities. It
  is for the Denon, which carries the LG's "sleep" message to the PS5. The plan keeps it as
  a separate task at the end of part 4, done only if the owner's test shows that it helps.

## Server

- `GET /api/remotes`: the descriptions, each with its load status. `GET
  /api/remotes/{id}/drawing`: the SVG.
- `GET /api/remote` (the phone app's) also returns the running activity's screen entries.
  `POST /api/screen/{index}` runs one, with the activity's id and the entry's label in the body;
  `409` if either no longer matches, so a late tap never does the wrong thing.
- `GET /api/activities/{id}/buttons`: for every function, its steps and where they come from:
  `own`, `role` (and which), `global` or `none`. The page needs this to show and reset a button.
- Edits use the existing `PATCH /api/activities/{id}` and global-button endpoints with
  `If-Match`, so validation, history and undo work as they do today. A `409` shows
  "changed elsewhere" and reloads.
- `GET /api/remotes/{id}/export`: a self-contained JSON for a loader: the chosen activities with
  their power, inputs, `on_start`, resolved buttons, screen entries and off order; the devices with their
  infrared codes and, per code, its timings from `codes.encode`. A button or screen entry with
  any step the remote cannot do (another driver, no code, `wait_for`) is left out **as a
  whole**, never shortened, and listed in `left_out` with the reason. In `on_start`, the
  step alone is left out and listed, as the rest of the activity is still useful. Global
  buttons and `off_steps` are always listed there: the 550 starts activities from its own screen and
  has no steps for "off".
  It carries `fingerprint`, a hash of its content.
  The export also has `parts`: a hash per activity, device and the off order.
- `POST /api/remotes/{id}/loaded {fingerprint, parts}`: the loader reports success; the state file
  keeps both, and the time. Load status is `never`, `current`, `changed` or `unknown`. For
  `changed` it names the parts that differ ("PS5, LG TV"); it does not count edits. An edit
  that does not concern the 550 does not make it "changed". No codes are stored in the state.
- `PATCH /api/remotes/{id} {activities}` changes the list in the setup, like the other edits
  (`If-Match`, history, undo). Deleting an activity removes it from these lists and says so, as
  it does for global buttons. Claude gets the same through a `save_remote` tool.
- **The 550 acts without the server.** The server cannot know what the 550 turned on, off or
  switched. So once a remote with a loader has been loaded, its memory of power and inputs
  counts as unknown for planning (*my call*, until the server can ask the devices themselves):
  - Starting an activity sends every power-on and input it needs, every power-off for devices
    it does not use, and always its `on_start` steps, also when it is believed to be running.
  - "Off" sends every power-off and the `off_steps`.
  - Only separate "on" and "off" commands are sent. A device with only a power toggle is left
    alone, and the result says so in a warning.
  - Cost: starting an activity always includes the warm-up wait.
  - After the 550 started something, the page shows no running activity. Each activity in the
    list then has "already running": `POST /api/activities/{id}/assume` makes it the current one
    and sends nothing.

## Codes for LG, Denon and Apple TV

- `import_codes` (the tool Claude uses) and its endpoint accept a second source besides Flipper
  files: a manufacturer and model from the archive. The Mac fetches the record and passes
  names and timings; the server decodes them with `codes.decode`, or stores `raw`.
  Repeat timings are used when the archive has them.
- As with Flipper files, without a mapping it only lists names. Codes never appear in
  Claude's view, and none are copied into the repository.
- Commands that open factory menus or change pairing are never offered: `In-Start`, `In-Stop`,
  `ServiceMenu`, `Pair`, `UnPair`, `Reboot`.

## Page

The **Remote** tab gets a chooser: "Simple" (today's layout), "Harmony 550", "Smart Control".
The choice is remembered in the browser. A switch at the top changes between Use and Customize;
it always starts in Use.

```
 [Simple] [Harmony 550] [Smart Control]        Use | Customize
 ┌──────────────┐   Customize: PS5 ▾
 │  Apple TV    │   Menu
 │  PS5         │   Does:  LG TV – Back          (own)
 │  Smart TV    │   [Device ▾] [Command ▾]  [+ step]
 │  ▲ ◀ OK ▶ ▼  │   [Reset to default: nothing]
 │  Vol   Ch    │   [Save]
 └──────────────┘   Not on the 550 yet: PS5, LG TV
```

- **Use.** A click runs the function through the existing button endpoint, with the existing
  press-and-hold and keep-alive. Keys that do nothing are dimmed. The screen area lists the
  activities; while one runs, its screen entries, with a way back to the list. The fixed key
  `off` turns everything off and `activities` shows the list. Nothing is sent in Customize.
- **Customize.** Choose an activity, click a key: what it does, and why. Pick a device and a
  command, or several steps with waits, or reset to the default. Clicking the screen area
  edits the short name and the entries: label, steps, order. A counter shows what fits. With no
  activity chosen, it edits which activities the remote has, and their order.
  Steps that the chosen remote cannot send itself are marked "app only" when it has a loader.
- On a phone the editor opens below the picture. Every key has a name for screen readers and
  works with the keyboard.
- **Load status**, for remotes with a loader: what has not been loaded, and the command to run.

## Loading the 550

The 550 needs USB, and the server will run in the cluster. So loading runs on the Mac:
`tools/load-remote harmony-550`, or "load my 550" to Claude through a new MCP tool, which asks for
permission like `press_button`. The page shows the command; it cannot start it. *My call:* a
background helper that the page could talk to would be one more thing to install and secure.

1. Fetch the export and print what will be on the remote and what is left out. `--dry-run` ends
   after step 2.
2. Build the file, and read it back to compare activities, buttons and labels with the export.
3. Check that exactly one Harmony 550 is connected. Save what is on it to
   `~/.local/share/myharmony/backups/`, and keep every backup. No backup, no write.
4. Write, read back, compare. Report `loaded` only if it is identical.
5. `--restore <backup>` puts a saved file back. Each backup has a note beside it with the
   fingerprint and parts it was loaded from, which are reported again; for a backup without one the
   status becomes `unknown`.

- **License.** The bridge that calls Afterglow's Python code lives in `tools/afterglow-bridge/`
  with its own GPL-3.0 license file. The MIT side starts it as a separate program and exchanges
  files with it, and never imports it. Afterglow is not copied: on first use the loader
  fetches a pinned commit, whose id is its checksum, and the USB library, whose SHA-256 it checks.
- Afterglow has no pause before a device's "off". The bridge adds `off_delay_ms` while it
  runs, without changing the download. We offer the change to the Afterglow project later,
  if the owner wants that.
- Device codes are passed as protocols where Afterglow has the same one, otherwise as timings.

## Guidance for other agents

- `AGENTS.md` at the top of the repository: what the project is, how to run and test it, the rules
  (nothing is sent to real devices without the owner, no home-network details, licenses), and
  links to the guides.
- `docs/extending/add-a-remote.md`: a worked example from photo to passing check.
- `docs/extending/add-a-device.md`: devices are data in the setup; where codes come from.
- `docs/extending/add-a-driver.md`: when a device needs a program (network control), the driver
  interface, and the fake board as the model for its tests.
- A test follows the links and runs the guides' check commands, so they cannot go stale silently.

## Testing

- Check command: a good folder, and one broken folder per problem it reports.
- Model, planner (off order, resend after a load), origin of a button's steps, export and
  fingerprint: unit tests. Existing setups load unchanged.
- Page: Playwright on phone and desktop sizes, over both remotes, in simulation: use, hold,
  customize, reset, labels, conflict, load status.
- Loader: against a stand-in for the bridge in CI. The bridge itself is tested on the Mac,
  including reading back its built file; CI does not download Afterglow.
- With the owner: (1) the 550's signals for LG and Denon, recorded by the T-Embed, match
  the setup's codes; (2) the T-Embed controls LG, Denon and Apple TV, at a time the owner
  picks; (3) a button changed in the page works on the 550 after loading.

## Sources, pinned

- Archive: `github.com/harmonic-afterglow/harmony-ir-archive`, read through its static JSON API
  (`https://harmonic-afterglow.github.io/harmony-ir-archive/api/v1`: manufacturer list, device by
  id, command set by hash). `pronto` and `prontoRepeat` are Pronto hex: carrier and timings. The
  repository commit checked on 2027-01-01 is `9a8b5e75bf53cbc201cc98ae344b247c85e1e566`. Records used: LG `OLED77CXPUA`, Denon
  `AVR-X2700H`, Apple `Apple TV (4K /5th generation)`.
- Afterglow: `github.com/harmonic-afterglow/afterglow`, commit
  `42db55a08f0ff6289358ca06e686da09374101ff` (0.3.0). Its USB library (`libconcord`) comes from
  `afterglow-dump-macos-arm64.zip` of Afterglow Dump 0.3.2, SHA-256
  `87694d00f6e942cc160a9a7f571b6f19587039065154aac36cce99553dc1e24f`.

## Order of work

Each part is useful alone and is its own pull request.

1. Codes from the archive, and the owner's activities in the setup.
2. Remote descriptions, check, both drawings, Use mode.
3. Customize mode.
4. Export and loading the 550.
5. Guides. The check and `add-a-remote.md` come with part 2.

## Left to the builder

Module names, JSON details of the export, error texts, visual styling, and how the setup for the
owner's activities is entered (through the existing tools; it stays out of the repository).
