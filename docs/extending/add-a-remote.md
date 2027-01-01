# Add a remote

A remote is a folder with two files. The server finds the folder, and the web app shows the
remote, uses it and edits what its keys do. The only code you may have to touch is a list of
names, if a key does something no other remote has.

```
server/src/myharmony/remotes/<id>/
  remote.json    what the remote has: keys, screen, how it is loaded
  drawing.svg    what it looks like, one shape per key
```

`<id>` is lowercase letters, digits and dashes, such as `harmony-550`. Use the two folders
that are there as examples: `server/src/myharmony/remotes/harmony-550` has a screen and can be
loaded, `server/src/myharmony/remotes/harmony-smart-control` has neither.

## 1. Look at the remote

Take a photo straight from the front. List every key from top to bottom, with what is printed
on it. The photo is only for you: do not commit it.

## 2. Draw it

Draw your own picture with simple shapes, following the photo's proportions. Do not copy a
manufacturer's artwork or logo. The name in plain text is fine.

- Start with `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 1200">`; one unit per
  millimetre or pixel, as you like.
- Every key is one element, usually a group, with `id="key-<key>"`. Put everything that
  belongs to the key inside, including its label: the whole group is clickable.
- A rocker such as Vol + / − is two keys, so draw two shapes.
- A remote with a screen has a `rect` with `id="screen"` and its own `x`, `y`, `width` and
  `height`; a `transform` is not seen. Leave it empty: the app writes a heading line and the
  entries into it.
- No other ids. Only these elements: `svg`, `g`, `path`, `rect`, `circle`, `ellipse`, `line`,
  `polyline`, `polygon`, `text`, `tspan`, `title`. Colors and sizes are attributes. Styles,
  classes, scripts, images, links, gradients and comments are refused, because the page puts
  the drawing into itself.

```svg
<g id="key-mute"><circle cx="66" cy="1352" r="25" fill="#f0c063"/></g>
```

## 3. Describe it

```json
{
  "schema": 1,
  "id": "my-remote",
  "name": "My Remote",
  "notes": "One or two sentences a user should know.",
  "buttons": [{"key": "mute", "function": "Mute", "label": "Mute"}],
  "fixed": [{"key": "power", "does": "off", "label": "Power"}],
  "screen": {"columns": 2, "rows": 2, "chars": 9, "keys": ["s1", "s2", "s3", "s4"]}
}
```

| Field | Meaning |
|---|---|
| `buttons` | keys a user can assign. `key` is the shape's id without `key-`. `function` is the shared name, see below. `label` is what screen readers say. |
| `fixed` | keys nobody can assign. `does` is `off` (everything off), `activities` (show the list), `page-back`, `page-next` (turn the screen's page) or `none`. |
| `screen` | `columns` and `rows` of entries, and `chars`, how many characters of an entry fit; longer ones are cut and get a “…”. `keys` are the keys beside the entries in reading order: they need shapes, but are listed only here, and are called “Screen entry 1” and so on. Leave `screen` out if there is none. If more entries exist than fit, `page-back` and `page-next` keys turn the page, or a click on the page number. |
| `loader` | how a setup gets onto the real remote. Leave it out: only the Harmony 550 has one. |

`function` is a name from `BUTTONS` in `server/src/myharmony/buttons.py`. All remotes and the
phone app share these names, so "Mute" in an activity is Mute everywhere. Choose by what the key
is for, not by what is printed on it: "Prev" on the 550 is `Back`. Each function can be on one
key only. If nothing fits, add a name at the end of `BUTTONS`. Add it to a role in `ROLE_BUTTONS`
if a device should get it without being asked, and to `REPEATING_BUTTONS` if holding the key
should repeat it.

## 4. Check it

```sh
cd server
.venv/bin/python -m myharmony.remotes check
```

The check lists everything that is missing or not allowed. Repeat until it says "good". The
tests run the same check over every folder, so there is no test to write.

## 5. Try it

Start the server in simulation mode as the README says, with a copy of
`server/tests/fixtures/config-basic.yaml` as the setup, because the app may change it. Leave
`MYHARMONY_BIND` out. Open the Remote tab and choose your remote.

Start an activity, then click every key in "Use". The log on the Setup page shows what was sent.
A grey key is not a mistake: this activity has nothing for it, which is always so for a new name.
Give it a command in "Customize" and try again. Look at it in a narrow window too.

Finally run all checks that `AGENTS.md` lists.
