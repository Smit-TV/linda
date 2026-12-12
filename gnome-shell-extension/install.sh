#!/usr/bin/env bash
# Build and install the Linda GNOME Shell extension, which tells Linda where windows and the mouse
# pointer are on the screen in a Wayland session.
#
#   ./install.sh            build it, install it for this user and enable it
#   ./install.sh build      only build the bundle, into build/ beside this script
#   ./install.sh install    the same as no argument
#   ./install.sh uninstall  disable it and remove it for this user
#
# GNOME Shell in a Wayland session loads a newly installed extension only at the next login: the
# script enables it there and says so when the running shell cannot load it now.

set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
uuid=linda@getlinda.github.io
source=$here/$uuid
out=$here/build
bundle=$out/$uuid.shell-extension.zip
userDir=${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/$uuid

say() { printf '%s\n' "$*"; }
fail() {
	printf 'install.sh: %s\n' "$*" >&2
	exit 1
}
have() { command -v "$1" >/dev/null 2>&1; }

build() {
	mkdir -p -- "$out"
	rm -f -- "$bundle"
	if have gnome-extensions; then
		gnome-extensions pack --force --out-dir="$out" "$source"
	else
		# The bundle is a plain zip of the extension's files, at its top level.
		(cd -- "$source" && python3 -m zipfile -c "$bundle" ./*)
	fi
	[ -f "$bundle" ] || fail "no bundle was made at $bundle"
	say "Built $bundle"
}

# Whether GNOME Shell runs in this session and answers on the session bus.
shellRuns() {
	have gdbus && gdbus introspect --session --dest org.gnome.Shell --object-path /org/gnome/Shell \
		>/dev/null 2>&1
}

# Add the extension to the ones GNOME Shell enables at login, whether or not it runs now.
enableAtLogin() {
	have gsettings || return 1
	python3 "$here/enabled.py" add "$uuid"
}

install() {
	build
	if have gnome-extensions && shellRuns; then
		gnome-extensions install --force "$bundle"
	else
		rm -rf -- "$userDir"
		mkdir -p -- "$userDir"
		python3 -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' \
			"$bundle" "$userDir"
	fi
	say "Installed into $userDir"
	if have gsettings && [ "$(gsettings get org.gnome.shell disable-user-extensions 2>/dev/null)" = true ]; then
		say "Note: user extensions are switched off in GNOME (disable-user-extensions); switch them on in"
		say "the Extensions application for Linda to use this one."
	fi
	if have gnome-extensions && shellRuns && gnome-extensions enable "$uuid" 2>/dev/null; then
		say "Enabled. Linda finds it the next time it is asked to move the mouse."
	elif enableAtLogin; then
		say "Enabled from the next login: GNOME Shell in a Wayland session loads a newly installed"
		say "extension only then. Log out and back in."
	else
		say "Enable it in the Extensions application, or with: gnome-extensions enable $uuid"
	fi
}

uninstall() {
	if have gnome-extensions && shellRuns; then
		gnome-extensions disable "$uuid" 2>/dev/null || true
		gnome-extensions uninstall "$uuid" 2>/dev/null || true
	fi
	if have gsettings; then
		python3 "$here/enabled.py" remove "$uuid" || true
	fi
	rm -rf -- "$userDir"
	say "Removed $uuid"
}

case ${1:-install} in
build) build ;;
install) install ;;
uninstall) uninstall ;;
*) fail "unknown command '$1': use build, install or uninstall" ;;
esac
