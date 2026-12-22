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
NO_EXTENSION = (
	"Not available in this Wayland session: Linda's GNOME Shell extension is not installed or not enabled."
)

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
		#: Where GetPointerColor says the pointer is: where it last moved, unless colorPlace says otherwise.
		self.place = (5, 6)
		self.colorPlace = None
		#: Seconds GetPointerColor takes to answer, as from a busy GNOME Shell.
		self.colorDelay = 0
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
			# As the extension does, a watcher asking again is one watcher.
			if sender not in self.watchers:
				self.watchers.append(sender)
			invocation.return_value(None)
		elif method == "UnwatchPointer":
			self.watchers.remove(sender)
			invocation.return_value(None)
		elif method == "GetPointerColor":
			reply = GLib.Variant("(iiyyy)", (*(self.colorPlace or self.place), *self.color))
			if not self.colorDelay:
				invocation.return_value(reply)
			else:
				later = GLib.timeout_source_new(int(self.colorDelay * 1000))
				later.set_callback(lambda *args: invocation.return_value(reply) or GLib.SOURCE_REMOVE)
				later.attach(self._context)
		else:
			invocation.return_value(GLib.Variant("(ii)", (5, 6)))

	def _property(self, connection, sender, path, interface, name):
		return GLib.Variant("u", self.version)

	def enableAnew(self, sayReady):
		"""What GNOME Shell does to the extension as the screen is locked and unlocked: enabled anew, it
		knows of no watcher, and from version 3 says it is Ready."""
		self.watchers.clear()
		if sayReady:
			self.connection.emit_signal(
				None, shellWindows.OBJECT_PATH, shellWindows.INTERFACE, "Ready", None
			)
			self.connection.flush_sync(None)

	def move(self, x, y):
		self.place = (x, y)
		for watcher in self.watchers:
			self.connection.emit_signal(
				watcher, shellWindows.OBJECT_PATH, shellWindows.INTERFACE, "PointerMoved",
				GLib.Variant("(ii)", (x, y)),
			)
		self.connection.flush_sync(None)


def watchingColours(extension):
	"""A PointerWatch that wants the colour under the pointer, once the extension sends it moves."""
	watch = shellWindows.PointerWatch(lambda x, y: None, lambda: True)
	watch.start()
	assert until(lambda: extension.watchers)
	return watch


def movedTo(extension, x, y, color):
	"""Move the pointer to x, y over color, and wait for the colour there to be heard."""
	extension.color = color
	extension.move(x, y)
	assert until(lambda: shellWindows.colourAt(x, y) == color)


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
		# Heard before NVDA moves the pointer, which any move heard after would end the wait for.
		until(lambda: len(delivered) == 1)
		# The move to where NVDA put the pointer through linda-keyd is its own, once: moved away and back
		# by hand, the pointer's moves are the user's.
		pointer._helperAt = pointer._expectedMove = (300, 400)
		extension.move(300, 400)
		until(lambda: len(delivered) == 2)
		extension.move(500, 600)
		until(lambda: len(delivered) == 3)
		extension.move(300, 400)
		until(lambda: len(delivered) == 4)
		# NVDA puts it there again, and the user moves it elsewhere before GNOME Shell tells of the move:
		# the wait for NVDA's move ends, and the user's move back is the user's.
		pointer._expectedMove = (300, 400)
		extension.move(700, 800)
		until(lambda: len(delivered) == 5)
		extension.move(300, 400)
		result["delivered"] = until(lambda: len(delivered) == 6)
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
	assert value["moves"] == [
		[message, 100, 200, False],
		[message, 300, 400, True],
		[message, 500, 600, False],
		[message, 300, 400, False],
		[message, 700, 800, False],
		[message, 300, 400, False],
	]
	# Asked again every second here, and let go of once.
	assert value["calls"][0] == "WatchPointer"
	assert value["calls"][-1] == "UnwatchPointer"
	assert set(value["calls"]) == {"WatchPointer", "UnwatchPointer"}
	assert value["watchersLeft"] == []


@pytest.mark.rigSession("x11")
def test_trackingFollowsTheMovesAgainOnceTheScreenIsUnlocked(tmp_path: Path):
	"""GNOME Shell disables its extensions while the screen is locked and enables them anew as it is
	unlocked, and the extension then knows of no watcher: audio coordinates and the object under the mouse
	were silent after Super+L. Linda asks again as the extension says it is Ready, and an extension that
	never says so is asked again within WATCH_RETRY_SECONDS."""
	value = run(
		tmp_path,
		"""
		from linuxPlatform import pointer

		shellWindows.WATCH_RETRY_SECONDS = 30
		extension = Extension(version=3)
		delivered = []
		watcher = pointer.ShellWatcher(lambda *event: delivered.append(event[1:3]))
		watcher.start()
		result = {"watched": until(lambda: extension.watchers)}
		extension.enableAnew(sayReady=True)
		# Well within the 30 seconds between asks: it is the Ready that is heard.
		result["readyHeard"] = until(lambda: extension.watchers, seconds=3)
		extension.move(10, 20)
		result["movedAfterReady"] = until(lambda: (10, 20) in delivered)
		watcher.stop()

		shellWindows.WATCH_RETRY_SECONDS = 1
		extension.version = 2
		delivered.clear()
		watcher = pointer.ShellWatcher(lambda *event: delivered.append(event[1:3]))
		watcher.start()
		until(lambda: extension.watchers)
		extension.enableAnew(sayReady=False)
		result["askedAgain"] = until(lambda: extension.watchers, seconds=5)
		extension.move(30, 40)
		result["movedAfterAsking"] = until(lambda: (30, 40) in delivered)
		watcher.stop()
		""",
	)
	assert value == {
		"watched": True,
		"readyHeard": True,
		"movedAfterReady": True,
		"askedAgain": True,
		"movedAfterAsking": True,
	}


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


#: GNOME Shell 51's accessibles as its stage gave them: the window group holding a program's window, the
#: overview's panel as large as the screen, shown or not, listed before the top bar above it, whose
#: Activities button holds unnamed boxes, and the overview's unnamed background over the windows.
SHELL_TREE = """
from linuxPlatform.atspi import handler


class Node:
	def __init__(self, name, rect, children=(), shown=True, busName=":1.9"):
		self.name = name
		self.rect = rect
		self.children = list(children)
		self.shown = shown
		self.busName = busName

	def __repr__(self):
		return self.name


box = Node("icon box", (15, 0, 25, 29))
button = Node("Activities", (0, 0, 67, 29), [box])
bar = Node("top bar", (0, 0, 1920, 29), [button])
surface = Node("Wayland surface container", (0, 29, 1920, 1171))
windowGroup = Node("Window group", (0, 0, 1920, 1200), [Node("Wayland window", (0, 29, 1920, 1171), [surface])])
background = Node("overview background", (0, 0, 1920, 1200))
overview = Node("Overview", (0, 0, 1920, 1200), [background])
wifiLabel = Node("Wi-Fi", (1602, 185, 32, 19))
wifi = Node("", (1563, 181, 124, 44), [wifiLabel])
# Quick settings, in a layer with no size whose content has its own place.
quickSettings = Node("", None, [Node("", (1544, 29, 370, 327), [wifi])])
emptyLayer = Node("", None, [])
screen = Node("", (0, 0, 1920, 1200), [windowGroup, overview, bar, quickSettings, emptyLayer])
# The stage's own extents are not where it is.
stage = Node("Main stage", (0, 55, 89, 56), [screen])
shellApp = Node("gnome-shell", (0, 0, 0, 0), [stage])
otherApp = Node("gedit", (0, 0, 0, 0), busName=":1.20")


class Client:
	def isHung(self, busName):
		return False

	def toolkit(self, node):
		return "clutter" if node.busName == ":1.9" else "gtk"

	def children(self, node):
		return node.children

	def name(self, node):
		return node.name

	def extents(self, node):
		return node.rect

	def states(self, node):
		return frozenset({"visible", "showing"} if node.shown else {"visible"})


class Obj:
	def __init__(self, node, transparent, parent=None):
		self.node = node
		self.name = node.name
		self.beTransparentToMouse = transparent
		self.parent = parent


OBJECTS = {}
OBJECTS[stage] = Obj(stage, False)
OBJECTS[screen] = Obj(screen, True, OBJECTS[stage])
OBJECTS[bar] = Obj(bar, True, OBJECTS[screen])
OBJECTS[button] = Obj(button, False, OBJECTS[bar])
OBJECTS[box] = Obj(box, True, OBJECTS[button])
OBJECTS[overview] = Obj(overview, True, OBJECTS[screen])
OBJECTS[background] = Obj(background, True, OBJECTS[overview])
shellWindows._client = Client
handler.applications = lambda: [otherApp, shellApp]
handler.getObject = lambda node: OBJECTS.get(node)
"""


@pytest.mark.rigSession("x11")
def test_theShellsOwnObjectsAreFoundUnderThePointerBeforeTheWindowsBeneath(tmp_path: Path):
	value = run(
		tmp_path,
		SHELL_TREE
		+ textwrap.dedent(
			"""
		from linuxPlatform import pointer

		windowsAsked = []
		shellWindows.windowPoint = lambda x, y: windowsAsked.append([x, y]) or ("topLevel", x - 100, y - 50)
		handler._hitTest = lambda windows, active, x, y: "inWindow"
		OBJECTS["inWindow"] = Obj(Node("text field", (0, 0, 1, 1), busName=":1.20"), False)
		result = {}
		# The overview open: the top bar above it, then its background over the windows.
		found = shellWindows.shellNodeAt(30, 14)
		result["shellNode"] = [repr(found[0]), repr(found[1]), repr(found[2])]
		topBar = pointer.objectAtScreenPoint(30, 14)
		result["topBar"] = [topBar[0].name, topBar[1], topBar[2]]
		result["overview"] = pointer.objectAtScreenPoint(960, 600)
		# The overview closed: its panel is not shown, and a program's window is under the point.
		overview.shown = False
		result["overWindow"] = shellWindows.shellNodeAt(960, 600)
		window = pointer.objectAtScreenPoint(960, 600)
		result["window"] = [window[0].name, window[1], window[2]]
		result["windowsAsked"] = windowsAsked
		# Quick settings, open over the window, in their layer with no size.
		found = shellWindows.shellNodeAt(1610, 190)
		result["quickSettings"] = repr(found[0])
		quickSettings.shown = False
		result["quickSettingsClosed"] = shellWindows.shellNodeAt(1610, 190)
		"""
		),
	)
	assert value["shellNode"] == ["icon box", "Main stage", ""]
	# The unnamed box gives way to the button around it, at the point on the screen itself.
	assert value["topBar"] == ["Activities", 30, 14]
	# The overview covers the windows: nothing named there, and no window is asked for.
	assert value["overview"] is None
	# Over a program's window the stage reaches only the panel as large as the screen.
	assert value["overWindow"] is None
	assert value["window"] == ["text field", 860, 550]
	assert value["windowsAsked"] == [[960, 600]]
	assert value["quickSettings"] == "Wi-Fi"
	assert value["quickSettingsClosed"] is None


@pytest.mark.rigSession("x11")
def test_mouseTrackingsCommandsWorkWhileTheExtensionAnswersAndSayWhyNotWithout(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		import languageHandler

		languageHandler.setLanguage("en")
		import NVDAHelper  # noqa: F401
		import config
		import globalCommands
		import platformFeatures
		import ui

		spoken = []
		ui.message = spoken.append
		commands = globalCommands.commands
		feature = platformFeatures.Feature.MOUSE_TRACKING
		result = {"supported": platformFeatures.isSupported(feature)}
		before = config.conf["mouse"]["enableMouseTracking"]
		commands.script_toggleMouseTracking(None)
		result["without"] = [list(spoken), config.conf["mouse"]["enableMouseTracking"] == before]
		spoken.clear()

		extension = Extension(version=3)
		shellWindows.forget()
		commands.script_toggleMouseTracking(None)
		result["with"] = [len(spoken), config.conf["mouse"]["enableMouseTracking"] != before]
		""",
	)
	assert value["supported"] is True
	assert value["without"] == [[NO_EXTENSION], True]
	assert value["with"] == [1, True]


@pytest.mark.rigSession("x11")
def test_anUnnamedStageStillEndsTheClimbUnderThePointer(tmp_path: Path):
	value = run(
		tmp_path,
		SHELL_TREE
		+ textwrap.dedent(
			"""
		from linuxPlatform import pointer

		# A stage with no name is transparent to the mouse too, and the application is above it.
		OBJECTS[stage] = Obj(stage, True, Obj(shellApp, False))
		OBJECTS[screen].parent = OBJECTS[stage]
		result = {"overview": pointer.objectAtScreenPoint(960, 600)}
		"""
		),
	)
	# The overview's unnamed background names nothing: the application is not said instead.
	assert value["overview"] is None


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
		watch = watchingColours(extension)
		result = {}
		movedTo(extension, 5, 6, (0xFF, 0x80, 0x40))
		pixel = screenBitmap.pointerPixel(5, 6)
		result["pixel"] = [pixel.rgbRed, pixel.rgbGreen, pixel.rgbBlue]
		result["brightness"] = screenBitmap.rgbPixelBrightness(pixel)

		beeps = []
		tones.beep = lambda pitch, length, left, right: beeps.append([left, right])
		mouseHandler.scrBmpObj = ScreenBitmap(1, 1)
		config.conf["mouse"]["audioCoordinates_minVolume"] = 0.0
		config.conf["mouse"]["audioCoordinates_maxVolume"] = 1.0
		for color in [(0, 0, 0), (255, 255, 255)]:
			movedTo(extension, 0, 0, color)
			mouseHandler.playAudioCoordinates(0, 0, 1280, 1024, wx.Point(0, 0), True, 3)
		result["beeps"] = beeps
		watch.stop()
		""",
	)
	assert value["pixel"] == [0xFF, 0x80, 0x40]
	assert value["brightness"] == int(0.3 * 0x40 + 0.59 * 0x80 + 0.11 * 0xFF)
	# At the left edge, silent over black and loudest over white.
	assert value["beeps"] == [[0, 0], [85, 0]]


@pytest.mark.rigSession("x11")
def test_audioCoordinatesPlayAtFullVolumeWhenTheExtensionGivesNoColour(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		import wx

		import config
		import mouseHandler
		import tones
		from linuxPlatform import screenBitmap
		from linuxPlatform.screenBitmap import ScreenBitmap

		# No extension answers.
		result = {"pixel": screenBitmap.pointerPixel(0, 0)}
		beeps = []
		tones.beep = lambda pitch, length, left, right: beeps.append([left, right])
		mouseHandler.scrBmpObj = ScreenBitmap(1, 1)
		config.conf["mouse"]["audioCoordinates_minVolume"] = 0.0
		config.conf["mouse"]["audioCoordinates_maxVolume"] = 1.0
		mouseHandler.playAudioCoordinates(0, 0, 1280, 1024, wx.Point(0, 0), True, 3)
		result["beeps"] = beeps
		""",
	)
	assert value["pixel"] is None
	# Not stopped: at the left edge, at full volume.
	assert value["beeps"] == [[85, 0]]


@pytest.mark.rigSession("x11")
def test_audioCoordinatesSoundNoColourTakenWhereThePointerHasMovedOnTo(tmp_path: Path):
	"""The pointer moves on between the event and the question: the colour the extension gives is of
	another place, and the tone plays at full volume rather than as that place's brightness. With a
	monitor left of the primary one, the desktop's corner and the event's place are negative."""
	value = run(
		tmp_path,
		"""
		import wx

		import config
		import mouseHandler
		import tones
		from linuxPlatform.screenBitmap import ScreenBitmap

		extension = Extension(version=2)
		watch = watchingColours(extension)
		beeps = []
		tones.beep = lambda pitch, length, left, right: beeps.append([left, right])
		mouseHandler.scrBmpObj = ScreenBitmap(1, 1)
		config.conf["mouse"]["audioCoordinates_minVolume"] = 0.0
		config.conf["mouse"]["audioCoordinates_maxVolume"] = 1.0
		# The pointer moved to 0, 0, and the extension gives a black pixel at 1200, 900.
		extension.colorPlace = (1200, 900)
		movedTo(extension, 1200, 900, (0, 0, 0))
		extension.move(0, 0)
		until(lambda: shellWindows.colourAt(0, 0) is not None, 0.5)
		mouseHandler.playAudioCoordinates(0, 0, 1280, 1024, wx.Point(0, 0), True, 0)
		# A desktop from -1920, 0, 3200 wide: the event at -1920, 10, at its left edge.
		extension.colorPlace = None
		movedTo(extension, -1920, 10, (0, 0, 0))
		mouseHandler.playAudioCoordinates(-1920, 10, 3200, 1080, wx.Point(-1920, 0), True, 0)
		# An event at -1920, 20, of which the extension gave nothing.
		mouseHandler.playAudioCoordinates(-1920, 20, 3200, 1080, wx.Point(-1920, 0), True, 0)
		result = {"beeps": beeps}
		watch.stop()
		""",
	)
	assert value["beeps"] == [
		# Another place's black does not silence the tone.
		[85, 0],
		# The black under the event's own place, on the left monitor, does.
		[0, 0],
		[85, 0],
	]


@pytest.mark.rigSession("x11")
def test_aBusyShellsColourHoldsNoMouseEventBackAndALateOneIsDropped(tmp_path: Path):
	"""GNOME Shell answers the colour half a second late: NVDA's main thread waits no longer than
	COLOUR_WAIT_SECONDS for it and plays the tone at full volume, and the answer, later than
	COLOUR_AGE_SECONDS, is not taken for the colour there afterwards."""
	value = run(
		tmp_path,
		"""
		import wx

		import config
		import mouseHandler
		import tones
		from linuxPlatform.screenBitmap import ScreenBitmap

		shellWindows.COLOUR_AGE_SECONDS = 0.2
		extension = Extension(version=2)
		watch = watchingColours(extension)
		beeps = []
		tones.beep = lambda pitch, length, left, right: beeps.append([left, right])
		mouseHandler.scrBmpObj = ScreenBitmap(1, 1)
		config.conf["mouse"]["audioCoordinates_minVolume"] = 0.0
		config.conf["mouse"]["audioCoordinates_maxVolume"] = 1.0
		extension.color = (0, 0, 0)
		extension.colorDelay = 0.5
		extension.move(0, 0)
		until(lambda: "GetPointerColor" in extension.calls)
		began = time.monotonic()
		mouseHandler.playAudioCoordinates(0, 0, 1280, 1024, wx.Point(0, 0), True, 0)
		result = {"took": time.monotonic() - began, "beeps": list(beeps)}
		time.sleep(0.8)
		result["late"] = shellWindows.colourAt(0, 0)
		watch.stop()
		""",
	)
	assert value["took"] < 0.2
	# Played at once, at full volume, without the black that came too late.
	assert value["beeps"] == [[85, 0]]
	assert value["late"] is None


@pytest.mark.rigSession("x11")
def test_theColourIsNotAskedForWhileAudioCoordinatesDoNotSoundTheBrightness(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		import config
		from linuxPlatform import pointer

		config.conf["mouse"]["audioCoordinatesOnMouseMove"] = False
		extension = Extension(version=2)
		delivered = []
		watcher = pointer.ShellWatcher(lambda *event: delivered.append(event))
		watcher.start()
		until(lambda: extension.watchers)
		extension.move(10, 10)
		until(lambda: len(delivered) == 1)
		result = {"withoutAudio": "GetPointerColor" in extension.calls}
		config.conf["mouse"]["audioCoordinatesOnMouseMove"] = True
		config.conf["mouse"]["audioCoordinates_detectBrightness"] = True
		extension.move(20, 20)
		until(lambda: len(delivered) == 2)
		until(lambda: "GetPointerColor" in extension.calls, 1)
		result["withBrightness"] = "GetPointerColor" in extension.calls
		watcher.stop()
		""",
	)
	assert value["withoutAudio"] is False
	assert value["withBrightness"] is True
