# Add a remote

A remote is a folder with two files. No program code is needed: the server finds the folder,
and the web app shows the remote, uses it and edits what its keys do.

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
- A remote with a screen has a rectangle with `id="screen"`. Leave it empty.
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
| `screen` | entries side by side and below each other, how many characters of an entry fit, and the keys beside the entries in reading order. Leave it out if there is no screen. |
| `loader` | how a setup gets onto the real remote. Leave it out: only the Harmony 550 has one. |

`function` is a name from `BUTTONS` in `server/src/myharmony/buttons.py`. All remotes and the
phone app share these names, so "Mute" in an activity is Mute everywhere. Choose by what the key
is for, not by what is printed on it: "Prev" on the 550 is `Back`. Each function can be on one
key only. If nothing fits, add a name at the end of `BUTTONS`, and to a role in
`ROLE_BUTTONS` if a device should get it without being asked.

## 4. Check it

```sh
cd server
python -m myharmony.remotes check
```

The check lists everything that is missing or not allowed. Repeat until it says "good". The
tests run the same check over every folder, so there is no test to write.

## 5. Try it

Start the server in simulation mode (see the README), open the Remote tab, and choose your
remote. In "Use", click every key once. Look at it on a narrow window too.
