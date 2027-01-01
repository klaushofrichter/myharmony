# Add a device

A device is something that is controlled: a TV, a receiver, a player. Devices are data in the
owner's setup, never code and never files in this repository. If infrared reaches the device,
this page is all you need. If it does not, see [Add a driver](add-a-driver.md).

## What a device is

```yaml
devices:
  projector:                       # the id: lowercase letters, digits, underscores
    name: Projector
    drivers: [esp_ir]              # how commands are sent, the preferred one first
    power: {"on": PowerOn, "off": PowerOff, warmup_ms: 8000}
    inputs: {HDMI 1: InputHdmi1}   # input name: the command that selects it
    commands:
      PowerOn: {esp_ir: {}}        # {} = no code yet
      PowerOff: {esp_ir: {}}
      InputHdmi1: {esp_ir: {}}
      DirectionUp: {esp_ir: {}}
```

- **power**: `on` and `off` are the best there is, because they can be sent again without harm.
  Use `toggle` only if the device has one code for both. `warmup_ms` is how long the device
  ignores commands after it was turned on. `always_on: true` is for devices nobody turns off.
- **commands**: give a command the name of the button it belongs to, such as `VolumeUp` or
  `DirectionUp`; `BUTTONS` in `server/src/myharmony/buttons.py` is the list. A device with a role
  in an activity (`volume`, `navigation`, `transport`, `channel`) then gets those buttons without
  further settings. Other commands can have any name made of letters and digits, such as `PictureMode`.
- **inputs**: a command that selects one input directly. A key that only steps to the next input
  cannot be used.

## Add it to a running server

The server checks every change, keeps the old version, and can undo it.

1. Add the device without codes. There is no tool for this yet, so read the whole setup, add the
   device, and save it. `If-Match` makes the server refuse if someone changed it meanwhile.

   ```bash
   H="Authorization: Bearer $(cat ~/.config/myharmony-secret)"
   curl -si -H "$H" "$MYHARMONY_URL/api/config"          # the ETag header is the revision
   curl -s -H "$H" -H "If-Match: <revision>" -X PUT \
        --data-binary @new-config.yaml "$MYHARMONY_URL/api/config"
   ```

   The setup contains the owner's codes: keep the file out of the repository and delete it
   afterwards.
2. Fill in the codes, from the best source to the last resort. The tools are those of the
   `myharmony` MCP server, see "Configure by talking to Claude" in `README.md`.
   - `find_models`, then `import_codes` with manufacturer and model: a public archive of
     Logitech's database. Call it without `mapping` first to see the names, then with one.
   - `import_codes` with a Flipper `.ir` file for the model.
   - `learn_command`: the owner points the old remote at the infrared device. Ask first, because
     their equipment may react.
3. Set what the import does not know with `save_device`: power, warm-up time and inputs.
4. Use it in an activity with `save_activity`.
5. Call `check`. It lists what each activity sends and what is missing.

Leave out service menu codes, such as LG's `In-Start` and `In-Stop`: a wrong press there can
damage a TV's settings.

## Try it

Without hardware, the same check runs on a file:

```bash
cd server
.venv/bin/python -m myharmony check tests/fixtures/config-basic.yaml
```

On the real device, `test_command` sends one command. Each time, ask the owner for a good moment.
Start with something harmless, such as volume up.

If a remote is loaded with the setup, like the Harmony 550, it has to be loaded again: the web
page says what is not on it yet.
