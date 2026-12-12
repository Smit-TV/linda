"""Mouse tracking in a GNOME Wayland session, through Linda's GNOME Shell extension (gnome-shell-extension/):
the moves it sends Linda once asked, handed on as the X display's are, and the object a move finds in the
window under the pointer, which is told the point in its window's space.

GNOME Shell itself is not in the rig: the extension is played on the rig's own session bus, on GNOME
Shell's name, by a connection of the test's. Run under the rig:

	nix develop . -c bash -c 'meson devenv -C build --workdir "$PWD" tests/linux/rig python3 -m pytest -q tests/linux/test_gnomeShellPointer.py'
"""

import textwrap
from pathlib import Path

import harness
import pytest

UNSET = dict.fromkeys(
	[
		"LINDA_SESSION_TYPE",
		"XDG_SESSION_TYPE",
		"XDG_CURRENT_DESKTOP",
		"WAYLAND_DISPLAY",
		"GAMESCOPE_WAYLAND_DISPLAY",
		"SWAYSOCK",
		"NIRI_SOCKET",
		"HYPRLAND_INSTANCE_SIGNATURE",
	]
)
GNOME_WAYLAND = {**UNSET, "LINDA_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "GNOME"}

PRELUDE = '''
import threading
import time

from gi.repository import Gio, GLib

from linuxPlatform import shellWindows

INTERFACE_XML = """
<node>
  <interface name="org.gnome.Shell.Extensions.Linda">
    <method name="GetPointer"><arg type="i" direction="out"/><arg type="i" direction="out"/></method>
    <method name="WatchPointer"/>
    <method name="UnwatchPointer"/>
    <method name="GetPointerColor">
      <arg type="i" direction="out"/><arg type="i" direction="out"/>
      <arg type="y" direction="out"/><arg type="y" direction="out"/><arg type="y" direction="out"/>
    </method>
    <property name="Version" type="u" access="read"/>
  </interface>
</node>"""


class Extension:
	"""The extension, on GNOME Shell's name, on a connection and a thread of its own."""

	def __init__(self, version):
		self.version = version
		self.calls = []
		self.watchers = []
		self.color = (0, 0, 0)
		self._context = GLib.MainContext.new()
		self._loop = GLib.MainLoop.new(self._context, False)
		ready = threading.Event()
		self._thread = threading.Thread(target=self._run, args=(ready,), daemon=True)
		self._thread.start()
		assert ready.wait(10)

	def _run(self, ready):
		self._context.push_thread_default()
		address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
		self.connection = Gio.DBusConnection.new_for_address_sync(
			address,
			Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
			None,
			None,
		)
		info = Gio.DBusNodeInfo.new_for_xml(INTERFACE_XML).interfaces[0]
		self.connection.register_object(
			shellWindows.OBJECT_PATH, info, self._method, self._property, None
		)
		self.connection.call_sync(
			"org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
			GLib.Variant("(su)", (shellWindows.BUS_NAME, 4)), GLib.VariantType("(u)"), 0, 2000, None,
		)
		ready.set()
		self._loop.run()

	def _method(self, connection, sender, path, interface, method, params, invocation):
		self.calls.append(method)
		if method == "WatchPointer":
			self.watchers.append(sender)
			invocation.return_value(None)
		elif method == "UnwatchPointer":
			self.watchers.remove(sender)
			invocation.return_value(None)
		elif method == "GetPointerColor":
			invocation.return_value(GLib.Variant("(iiyyy)", (5, 6, *self.color)))
		else:
			invocation.return_value(GLib.Variant("(ii)", (5, 6)))

	def _property(self, connection, sender, path, interface, name):
		return GLib.Variant("u", self.version)

	def move(self, x, y):
		for watcher in self.watchers:
			self.connection.emit_signal(
				watcher, shellWindows.OBJECT_PATH, shellWindows.INTERFACE, "PointerMoved",
				GLib.Variant("(ii)", (x, y)),
			)
		self.connection.flush_sync(None)


def until(condition, seconds=5):
	deadline = time.monotonic() + seconds
	while not condition():
		if time.monotonic() > deadline:
			return False
		time.sleep(0.02)
	return True
'''


def run(tmpPath: Path, code: str) -> dict:
	done = harness.runChild(tmpPath, PRELUDE + textwrap.dedent(code), env=GNOME_WAYLAND)
	done.assertClean()
	return done.value


@pytest.mark.rigSession("x11")
def test_trackingFollowsTheMovesTheExtensionSendsOnceItHasThemAndStopsThemOnLeaving(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		from linuxPlatform import pointer
		from linuxPlatform.pointer import WM_MOUSEMOVE

		shellWindows.WATCH_RETRY_SECONDS = 1
		extension = Extension(version=1)
		delivered = []
		watcher = pointer.ShellWatcher(lambda *event: delivered.append(list(event)))
		watcher.start()
		result = {}
		# Version 1 sends no moves: it is not asked for them, and is asked again later.
		time.sleep(0.3)
		result["askedOfVersion1"] = list(extension.calls)
		extension.version = 2
		result["watched"] = until(lambda: extension.watchers)
		extension.move(100, 200)
		# Where NVDA last put the pointer through linda-keyd is its own move.
		pointer._helperAt = (300, 400)
		extension.move(300, 400)
		result["delivered"] = until(lambda: len(delivered) == 2)
		result["moves"] = delivered
		result["message"] = WM_MOUSEMOVE
		watcher.stop()
		result["calls"] = extension.calls
		result["watchersLeft"] = extension.watchers
		""",
	)
	assert value["askedOfVersion1"] == []
	assert value["watched"]
	assert value["delivered"]
	message = value["message"]
	assert value["moves"] == [[message, 100, 200, False], [message, 300, 400, True]]
	assert value["calls"] == ["WatchPointer", "UnwatchPointer"]
	assert value["watchersLeft"] == []


@pytest.mark.rigSession("x11")
def test_aMoveFindsTheObjectInTheWindowUnderThePointerAndTellsItThePointInItsWindow(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		import wx

		import api
		import config
		import eventHandler
		import mouseHandler
		from linuxPlatform.atspi import handler


		class Display:
			def __init__(self, index):
				pass

			@staticmethod
			def GetCount():
				return 1

			def GetGeometry(self):
				return wx.Rect(0, 0, 1280, 1024)


		class Obj:
			sleepMode = False
			beTransparentToMouse = False

			def __init__(self, name, parent=None):
				self.name = name
				self.parent = parent


		wx.Display = Display
		config.conf["mouse"]["audioCoordinatesOnMouseMove"] = False
		window = Obj("window")
		label = Obj("label", window)
		label.beTransparentToMouse = True
		asked = []
		shellWindows.windowPoint = lambda x, y: asked.append([x, y]) or ("topLevel", x - 390, y - 328)
		handler._hitTest = lambda windows, active, x, y: ("node", windows, x, y)
		handler.getObject = lambda node: label
		mouseObjects = []
		api.getMouseObject = lambda: Obj("before")
		api.setMouseObject = lambda obj: mouseObjects.append(obj.name) or True
		events = []
		eventHandler.executeEvent = lambda name, obj, **kwargs: events.append([name, obj.name, kwargs])
		mouseHandler.executeMouseMoveEvent(500, 400)
		shellWindows.windowPoint = lambda x, y: None
		mouseHandler.executeMouseMoveEvent(10, 10)
		result = {"asked": asked, "mouseObjects": mouseObjects, "events": events}
		""",
	)
	assert value["asked"] == [[500, 400]]
	# The label is transparent to the mouse: the window it is in has it.
	assert value["mouseObjects"] == ["window"]
	assert value["events"] == [["mouseMove", "window", {"x": 110, "y": 72}]]


@pytest.mark.rigSession("x11")
def test_audioCoordinatesSoundTheBrightnessOfThePixelUnderThePointerAsTheExtensionGivesIt(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		import wx

		import config
		import mouseHandler
		import tones
		from linuxPlatform import screenBitmap
		from linuxPlatform.screenBitmap import ScreenBitmap

		extension = Extension(version=2)
		bitmap = ScreenBitmap(1, 1)
		result = {}
		extension.color = (0xFF, 0x80, 0x40)
		pixel = bitmap.captureImage(0, 0, 4, 4)[0][0]
		result["pixel"] = [pixel.rgbRed, pixel.rgbGreen, pixel.rgbBlue]
		result["brightness"] = screenBitmap.rgbPixelBrightness(pixel)

		beeps = []
		tones.beep = lambda pitch, length, left, right: beeps.append([left, right])
		mouseHandler.scrBmpObj = bitmap
		config.conf["mouse"]["audioCoordinates_minVolume"] = 0.0
		config.conf["mouse"]["audioCoordinates_maxVolume"] = 1.0
		for color in [(0, 0, 0), (255, 255, 255)]:
			extension.color = color
			mouseHandler.playAudioCoordinates(0, 0, 1280, 1024, wx.Point(0, 0), True, 3)
		result["beeps"] = beeps
		""",
	)
	assert value["pixel"] == [0xFF, 0x80, 0x40]
	assert value["brightness"] == int(0.3 * 0x40 + 0.59 * 0x80 + 0.11 * 0xFF)
	# At the left edge, silent over black and loudest over white.
	assert value["beeps"] == [[0, 0], [85, 0]]
