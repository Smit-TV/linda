# Linda's GNOME Shell extension

In a Wayland session no program but GNOME Shell knows where the windows are on the screen or where the
mouse pointer is, and AT-SPI gives each object's place in its own window only. This extension answers
both for Linda on the session bus, so that on GNOME Linda can move the mouse to the navigator object
(NVDA+numpad slash, or NVDA+Shift+M on the laptop layout) and the navigator object to the mouse
(NVDA+numpad star, or NVDA+Shift+N), follow the mouse as it moves (mouse tracking), and sound audio
coordinates with the brightness under the pointer.

It only answers questions: it does not move the pointer, which Linda does through linda-keyd, and does not
read what is typed. It runs in the user's session only, not on the lock screen.

It has been tested on GNOME Shell 51 (51.2), the only version `metadata.json` lists.

## Packages

Linda's native packages ship it as the optional subpackage `linda-gnome-shell-extension`. The extension is
only `extension.js` and `metadata.json`, with no schema to compile and no installer: a package copies
`linda@getlinda.github.io/` as it is to `/usr/share/gnome-shell/extensions/linda@getlinda.github.io/`.
It is installed disabled, and nothing is written to the dconf defaults or a user's home: each user turns
it on for their own session with `gnome-extensions enable linda@getlinda.github.io`, or in Extensions.

## Install from a checkout

To test from the source tree, this puts the extension in your own GNOME Shell extensions folder, where it
takes the place of a packaged one.

```bash
gnome-extensions pack --force --out-dir /tmp gnome-shell-extension/linda@getlinda.github.io
gnome-extensions install --force /tmp/linda@getlinda.github.io.shell-extension.zip
```

GNOME Shell in a Wayland session loads a newly installed extension only at login. Log out and back in,
then enable it:

```bash
gnome-extensions enable linda@getlinda.github.io
```

`gnome-extensions info linda@getlinda.github.io` then says `State: ACTIVE`. To remove it, run
`gnome-extensions uninstall linda@getlinda.github.io`.

## Interface

On the bus name `org.gnome.Shell`, object `/org/gnome/Shell/Extensions/Linda`, interface
`org.gnome.Shell.Extensions.Linda`:

* `RequestAccess() -> ay`, `CompleteAccess() -> b`: how a caller gets access, below. Everything else but
  `Version` and `Ready` is refused without it, with the error
  `org.gnome.Shell.Extensions.Linda.Error.AccessDenied`.
* `GetWindows() -> aa{sv}`: every window, the bottom of the stack first, each with `id`, `pid`, `title`,
  `wmClass`, `clientType`, `windowType`, `focused`, `visible`, and the rectangles `frame` (the window as
  it is seen), `buffer` (the whole surface, shadows included) and `client` (without the window manager's
  decorations), as `(x, y, width, height)` in the desktop's logical pixels.
* `GetPointer() -> (i, i)`: where the pointer is.
* `WatchPointer()`, `UnwatchPointer()`: start and stop the signal `PointerMoved(i x, i y)`, sent to the
  caller alone each time the pointer moves, at most every 50 ms and always the last place, until it
  unwatches or leaves the bus.
* `GetPointerColor() -> (i x, i y, y red, y green, y blue)`: where the pointer is, and the colour of the
  pixel under it. Only that pixel, so that no program can read the screen through the extension.
* `Ready()`: a signal sent to all as the extension is enabled, from version 3. GNOME Shell disables
  its extensions while the screen is locked and enables them anew as it is unlocked, and the extension
  then knows of no watcher: Linda asks for the moves again as it hears it, and every few seconds anyway.
* `Version` (`u`): the interface's version, now 4. It is the extension's `version` in `metadata.json`,
  so the two change together: each change to the interface raises it.

## Who gets access

Only the program `linda-keyd` is capturing the keyboard for. `RequestAccess` gives the caller 16 random
bytes, for it alone, once and for five seconds. The caller sends them to `linda-keyd` as `CONFIRM` and waits
for `CONFIRMED`. `CompleteAccess` then has the extension ask `linda-keyd` on the system bus whether its client
confirmed them. `linda-keyd` does not verify that its client is Linda, so any program it captures for would
get access too. That program already receives every key.

Access ends when `linda-keyd` stops capturing or leaves the bus, when the holder leaves the bus, and when
the screen locks. The caller then has to ask again. Without a `linda-keyd` that can be asked, nobody gets
access.

Linda's side is `source/linuxPlatform/shellWindows.py`.
