# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2026 Linda contributors
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Linda's GNOME Shell extension, which tells where windows are (see waylandWindows): whether it answers,
and turning it on when it does not.

GNOME Shell finds extensions in gnome-shell/extensions under each XDG data directory, but only as it
starts, so in a Wayland session a newly installed one is found at the next sign-in. Its Extensions
interface, which the gnome-extensions tool uses, tells whether it knows one and turns one on.
"""

import enum
import os
import shutil
import time
from pathlib import Path

from linuxPlatform import waylandWindows

EXTENSIONS_PATH = "/org/gnome/Shell/Extensions"
EXTENSIONS_INTERFACE = "org.gnome.Shell.Extensions"
#: ExtensionState's ACTIVE (ENABLED before GNOME 45), as GetExtensionInfo's "state" gives it.
STATE_ACTIVE = 1
#: Seconds an extension just turned on has to begin answering.
ENABLE_WAIT = 2.0


class Status(enum.Enum):
	#: It answers.
	READY = "ready"
	#: It was not known to the shell and is now installed for this user: it answers after the next sign-in.
	INSTALLED = "installed"
	#: The shell knows it and could not turn it on: extensions are off, or it failed or is too old.
	OFF = "off"
	#: The shell does not know it and Linda has no copy to install.
	MISSING = "missing"


def answers() -> bool:
	try:
		waylandWindows._gnomeCall("GetLayout")
	except (OSError, ValueError, TypeError):
		return False
	return True


def _call(method: str, *arguments: str):
	from gi.repository import Gio, GLib

	bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
	parameters = GLib.Variant(f"({'s' * len(arguments)})", arguments) if arguments else None
	return bus.call_sync(
		waylandWindows.GNOME_BUS_NAME,
		EXTENSIONS_PATH,
		EXTENSIONS_INTERFACE,
		method,
		parameters,
		None,
		Gio.DBusCallFlags.NO_AUTO_START,
		int(waylandWindows.TIMEOUT * 1000),
		None,
	).unpack()


def info() -> dict:
	"""What the shell knows of the extension: empty when it knows nothing."""
	from gi.repository import GLib

	try:
		return dict(_call("GetExtensionInfo", waylandWindows.GNOME_EXTENSION)[0])
	except GLib.Error:
		return {}


def source() -> Path | None:
	"""Linda's own copy of the extension: installed beside Linda's data, or in the checkout it runs from."""
	appDir = Path(__file__).resolve().parents[1]
	for candidate in (
		appDir.parent / "gnome-shell" / "extensions" / waylandWindows.GNOME_EXTENSION,
		appDir.parent / "linux" / "gnome-shell" / waylandWindows.GNOME_EXTENSION,
	):
		if (candidate / "metadata.json").is_file():
			return candidate
	return None


def userDirectory() -> Path:
	dataHome = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
	return Path(dataHome) / "gnome-shell" / "extensions" / waylandWindows.GNOME_EXTENSION


def ensure() -> Status:
	"""Have the extension answer: turn it on when the shell knows it, or else install it for this user."""
	from gi.repository import GLib

	if answers():
		return Status.READY
	known = info()
	if known:
		if int(known.get("state", 0)) != STATE_ACTIVE:
			try:
				_call("EnableExtension", waylandWindows.GNOME_EXTENSION)
			except GLib.Error:
				return Status.OFF
		deadline = time.monotonic() + ENABLE_WAIT
		while time.monotonic() < deadline:
			if answers():
				return Status.READY
			time.sleep(0.1)
		return Status.OFF
	copy = source()
	if copy is None:
		return Status.MISSING
	try:
		shutil.copytree(copy, userDirectory(), dirs_exist_ok=True)
	except OSError:
		return Status.MISSING
	# Turned on now, so that the shell runs it as it finds it at the next sign-in.
	try:
		from gi.repository import Gio

		# GSettings ends the process for a schema it does not have.
		schemas = Gio.SettingsSchemaSource.get_default()
		if schemas is None or schemas.lookup("org.gnome.shell", True) is None:
			return Status.INSTALLED
		settings = Gio.Settings.new("org.gnome.shell")
		enabled = list(settings.get_strv("enabled-extensions"))
		if waylandWindows.GNOME_EXTENSION not in enabled:
			settings.set_strv("enabled-extensions", [*enabled, waylandWindows.GNOME_EXTENSION])
			Gio.Settings.sync()
	except (GLib.Error, TypeError):
		pass
	return Status.INSTALLED
