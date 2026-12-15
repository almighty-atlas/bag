# Bag Shelf for DMS (Niri) — prototype

A bar widget for DankMaterialShell/Dux Modular Shell under Niri (vision C-02, Shared Shelf slice A,
[ADR-0048](../../docs/decisions/0048-dms-shelf.md)). Drop files, links or text on the bar icon
or into its popout, type a thought, or save the clipboard; the popout lists what was saved last
with "Öffnen", "Kopieren" (text, links) and "Laden" (files to the download folder).

The widget is only a surface: every request goes through [`bagc`](../cli/README.md), which keeps
the token in the keyring and retries with one Idempotency-Key, so a lost answer never stores
twice. Nothing is kept by the widget itself.

## Install

```sh
pipx install ./clients/cli                 # or: pipx upgrade bag-client
bagc login --url https://bag.example.org   # a token "Einstecken und lesen" from the Token page
bagc recent                                # works? then the widget will too

mkdir -p ~/.config/dms/plugins
ln -s "$PWD/clients/dms-shelf/BagShelf" ~/.config/dms/plugins/BagShelf
dms ipc call plugins reload bagShelf || dms ipc plugin-scan scan
```

Then in DMS: Settings → Plugins → enable "Bag Shelf", and add it to a bar section. Needs
`wl-clipboard` (`wl-paste`) for "Zwischenablage einstecken" and `dms cl copy` for "Kopieren".

Keyboard shortcut in `~/.config/niri/config.kdl` (any free key):

```kdl
binds {
    Mod+Shift+B { spawn "dms" "ipc" "call" "widget" "toggle" "bagShelf"; }
}
```

Logs while testing: `journalctl --user -f | grep -i -e bagShelf -e qml` or start the shell in a
terminal with `dms qs -v`.

## Test plan (please note what works, what does not, and any error text)

| # | Try | Expected |
|---|-----|----------|
| 1 | Click the bar icon | Popout "Tasche" opens and lists the last 8 items |
| 2 | Shortcut from above | Popout toggles on the focused screen |
| 3 | Drag a PDF from the file manager onto the **drop zone** | Icon spins, "In der Tasche.", PDF first in the list |
| 4 | Drag a file onto the **bar icon** (popout closed) | Saved the same way |
| 5 | Drag several files at once | "N Einträge in der Tasche." |
| 6 | Drag a link from Firefox/Chromium (address bar or a link) | Saved as a link |
| 7 | Drag selected text from a browser or editor | Saved as text |
| 8 | Type a thought, "Einstecken"; then a URL | Text item; link item |
| 9 | Copy a file in the file manager, "Zwischenablage einstecken" | File saved |
| 10 | Screenshot to clipboard (e.g. `grim -g "$(slurp)" - \| wl-copy`), then paste | PNG "Zwischenablage-….png" saved |
| 11 | "Öffnen" on an item | Opens it in the browser's Bag web app |
| 12 | "Kopieren" on a text or link, then paste somewhere | The text or URL |
| 13 | "Laden" on a file | Original with its file name in ~/Downloads (twice: error "exists") |
| 14 | Stop the server or Wi-Fi, drop a file | Red "Nicht gespeichert: …", nothing claimed as saved |
| 15 | `bagc logout`, open the popout | Red message naming `bagc login` |
| 16 | Saved item on another device (Mac browser, iPhone PWA) | Same item there after a refresh |
| 17 | Bar on the left or right edge | Icon still shown |

Not part of the prototype: dragging an item **out** of the popout into other apps (Wayland
drag-out is unproven, ADR-0020); please note if you would use it.

## Tests

`clients/dms-shelf/test/shelf.test.mjs` tests the plugin's logic (`shelf.js`) with Node;
`tests/test_bagc_clipboard.py` tests `bagc add --clipboard` and `bagc recent` against the app.
The QML itself has only been checked against the DMS plugin sources, not run.
