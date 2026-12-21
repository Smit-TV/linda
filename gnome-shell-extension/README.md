# Linda's GNOME Shell extension

In a Wayland session no program but GNOME Shell knows where the windows are on the screen or where the
mouse pointer is, and AT-SPI gives each object's place in its own window only. This extension answers
both for Linda on the session bus, so that on GNOME Linda can move the mouse to the navigator object
(NVDA+numpad slash, or NVDA+Shift+M on the laptop layout) and the navigator object to the mouse
(NVDA+numpad star, or NVDA+Shift+N).

It only answers questions: it does not move the pointer, which Linda does through linda-keyd, and does not
read what is typed. It runs in the user's session only, not on the lock screen.

## Install

This puts the extension in your own GNOME Shell extensions folder from the source tree. How Linda's
packages will ship it is being agreed in [#232](https://github.com/getlinda/linda/issues/232).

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

* `GetWindows() -> aa{sv}`: every window, the bottom of the stack first, each with `id`, `pid`, `title`,
  `wmClass`, `clientType`, `windowType`, `focused`, `visible`, and the rectangles `frame` (the window as
  it is seen), `buffer` (the whole surface, shadows included) and `client` (without the window manager's
  decorations), as `(x, y, width, height)` in the desktop's logical pixels.
* `GetPointer() -> (i, i)`: where the pointer is.
* `Version` (`u`): the interface's version, now 1.

Linda's side is `source/linuxPlatform/shellWindows.py`.
