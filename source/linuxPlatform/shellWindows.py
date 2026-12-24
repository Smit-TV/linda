"""Where windows and the pointer are on the screen in a GNOME Wayland session, as Linda's GNOME Shell
extension (gnome-shell-extension/ in the source tree) tells it.

In a Wayland session no program but the compositor knows where the windows are, and AT-SPI gives each
object's place in its own window only (atspi.client.WindowExtents). GNOME Shell's own Introspect
interface answers only the programs it trusts, and gives no window's place even then, so Linda asks the
extension, which answers on GNOME Shell's name:

	org.gnome.Shell /org/gnome/Shell/Extensions/Linda org.gnome.Shell.Extensions.Linda

GetWindows gives every window GNOME Shell manages, the bottom of the stack first, and GetPointer the
pointer's place, both in the desktop's logical pixels, which are those the absolute pointer linda-keyd
moves is mapped onto. The extension answers them only to a program with access, which NVDA has while
linda-keyd is capturing the keyboard for it (obtainAccess). Without the extension, or outside GNOME,
nothing here answers and the commands that need it say why.

From version 2 of its interface the extension also sends the pointer's moves to Linda alone once it has
asked (PointerWatch), which mouse tracking follows, and gives the colour of the pixel under the pointer,
which PointerWatch asks for as the pointer moves and audio coordinates sound as brightness (colourAt).

A window's place in AT-SPI's space for it is found from its top-level accessible's own extents there,
which match one of the rectangles GNOME Shell gives (spaceOrigin). Measured under GNOME Shell 51 by
clicking a check box at the place found: GTK 4 and Firefox measure from the window as it is seen, its
frame, and GTK 3 from the corner of the surface its shadows are drawn in, its buffer. Chromium's
top-level is the size of its buffer and its document that of its frame, which agree with the same rule.
"""

import dataclasses
import threading
import time
from collections import deque
from collections.abc import Callable

from logHandler import log

from linuxPlatform import displayServer

BUS_NAME = "org.gnome.Shell"
OBJECT_PATH = "/org/gnome/Shell/Extensions/Linda"
INTERFACE = "org.gnome.Shell.Extensions.Linda"
PROPERTIES_INTERFACE = "org.freedesktop.DBus.Properties"
#: Milliseconds GNOME Shell is waited for: it answers on its main loop, which draws the screen.
TIMEOUT_MS = 500
#: Seconds whether the extension answers is remembered, so that a command asked again soon after does
#: not wait again, while one enabled or disabled since is noticed.
AVAILABILITY_SECONDS = 5.0
#: The extension's error for a caller without access.
ACCESS_DENIED = "org.gnome.Shell.Extensions.Linda.Error.AccessDenied"
#: Seconds linda-keyd is waited for to say it holds the value the extension gave.
CONFIRM_SECONDS = 0.5
#: Pixels a top-level's size may differ from its frame's and still be taken as the same rectangle:
#: toolkits round fractional scales differently.
SIZE_SLACK = 2
#: The toolkit GNOME Shell's own objects are of: its top bar, overview, quick settings and notifications.
#: They are on Clutter's stage, the whole screen, so their positions are the screen's, in either space.
SHELL_TOOLKIT = "clutter"
#: Meta.WindowType of a program's main windows: normal, dialog, modal dialog and utility. Its menus and
#: tooltips are windows of their own to GNOME Shell too.
_MAIN_WINDOW_TYPES = frozenset({0, 3, 4, 7})
#: Names of the panels GNOME Shell 51 keeps programs' windows in, beneath what it draws of its own.
_WINDOW_GROUP_NAMES = frozenset({"Window group", "Wayland window", "Wayland surface container"})
#: Children of one of GNOME Shell's objects looked through for a point, at most: its app grid has one
#: for each program, on every page.
MAX_SHELL_CHILDREN = 1000
#: Objects with no size, one in another, looked into for a point, at most.
MAX_SIZELESS_DEPTH = 4
#: The extension's interface version that sends the pointer's moves and the colour under it.
WATCH_VERSION = 2
#: Seconds between asks to have the pointer's moves, which an extension enabled anew needs.
WATCH_RETRY_SECONDS = 5
#: Seconds stopping waits for the thread the moves are heard on.
WATCH_STOP_SECONDS = 2.0
#: Seconds the colour the extension gave at a place stays that place's, and a question for one is waited
#: on: a later answer is dropped.
COLOUR_AGE_SECONDS = 1.0
#: Seconds NVDA's main thread waits, at most, for the colour at a place asked for and not yet answered,
#: which audio coordinates otherwise play without.
COLOUR_WAIT_SECONDS = 0.03
#: Colours kept, the latest last.
COLOUR_SAMPLES = 8
#: The message bus, whose NameOwnerChanged says when GNOME Shell's name changes hands.
DBUS_NAME = "org.freedesktop.DBus"
DBUS_PATH = "/org/freedesktop/DBus"
#: Seconds between those asks while access is refused, and how many of them come so soon.
WATCH_SOON_SECONDS = 0.5
WATCH_SOON_TIMES = 10


@dataclasses.dataclass(frozen=True)
class ShellWindow:
	id: int
	pid: int
	title: str
	clientType: str
	windowType: int
	focused: bool
	visible: bool
	#: The window as it is seen: x, y, width and height on the screen.
	frame: tuple[int, int, int, int]
	#: The whole surface it draws, its shadows included.
	buffer: tuple[int, int, int, int]
	#: The part the program draws its own content in, the window manager's decorations left out.
	client: tuple[int, int, int, int]

	@classmethod
	def fromVariant(cls, values: dict) -> "ShellWindow":
		return cls(
			id=int(values.get("id", 0)),
			pid=int(values.get("pid", 0)),
			title=str(values.get("title", "")),
			clientType=str(values.get("clientType", "")),
			windowType=int(values.get("windowType", 0)),
			focused=bool(values.get("focused", False)),
			visible=bool(values.get("visible", True)),
			frame=tuple(values.get("frame", (0, 0, 0, 0))),
			buffer=tuple(values.get("buffer", (0, 0, 0, 0))),
			client=tuple(values.get("client", (0, 0, 0, 0))),
		)

	@property
	def rects(self) -> tuple[tuple[int, int, int, int], ...]:
		"""The frame, the buffer and the client rectangle, in the order a top-level is matched to them."""
		return (self.frame, self.buffer, self.client)

	def contains(self, x: int, y: int) -> bool:
		left, top, width, height = self.frame
		return left <= x < left + width and top <= y < top + height


def sameSize(rect: tuple[int, ...], size: tuple[int, ...]) -> bool:
	"""Whether rect, x, y, width and height, is of size, width and height, as near as toolkits round."""
	return abs(rect[2] - size[0]) <= SIZE_SLACK and abs(rect[3] - size[1]) <= SIZE_SLACK


class NotAvailable(Exception):
	"""The extension does not answer: this is not GNOME, it is not installed or not enabled, or GNOME Shell
	is busy."""


class AccessDenied(NotAvailable):
	"""The extension answers, but gives nothing to a program linda-keyd is not capturing the keyboard for."""


_available: tuple[float, bool] | None = None
#: One at a time: each value the extension gives out takes the place of the last.
_accessLock = threading.Lock()


#: Kept, as GLib closes the shared connection once nothing holds it, and the next one has another name on
#: the bus: access is given to a name.
_connection = None


def _bus():
	global _connection
	from gi.repository import Gio

	if _connection is None or _connection.is_closed():
		_connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
	return _connection


def _call(method: str, replyType: str, args=None, interface: str = INTERFACE):
	from gi.repository import Gio, GLib

	try:
		reply = _bus().call_sync(
			BUS_NAME,
			OBJECT_PATH,
			interface,
			method,
			args,
			GLib.VariantType(replyType),
			Gio.DBusCallFlags.NO_AUTO_START,
			TIMEOUT_MS,
			None,
		)
	except GLib.Error as e:
		if Gio.DBusError.get_remote_error(e) == ACCESS_DENIED:
			raise AccessDenied(e.message) from None
		raise NotAvailable(e.message) from None
	return reply.unpack()


def obtainAccess() -> bool:
	"""Prove to the extension that this is the program linda-keyd is capturing the keyboard for: the value
	it gives this program goes to linda-keyd over the connection the keys come from, and the extension
	asks linda-keyd about it. Whether it gave access.

	:raise NotAvailable: the extension does not answer, or gives no values as linda-keyd is not there."""
	from linuxPlatform import inputHook

	with _accessLock:
		(value,) = _call("RequestAccess", "(ay)")
		if not inputHook.confirmAccess(bytes(value), CONFIRM_SECONDS):
			return False
		(granted,) = _call("CompleteAccess", "(b)")
	return granted


def _callWithAccess(method: str, replyType: str):
	"""Call a method that needs access, getting it first where there is none: access ends whenever
	linda-keyd lets go of the keyboard, and the extension does not give it back by itself."""
	try:
		return _call(method, replyType)
	except AccessDenied:
		if not obtainAccess():
			raise
	return _call(method, replyType)


def isAvailable() -> bool:
	"""Whether the extension answers in this session, which is asked at most every AVAILABILITY_SECONDS."""
	global _available
	if not displayServer.isWayland() or displayServer.compositor() != "gnome":
		return False
	now = time.monotonic()
	if _available is not None and now - _available[0] < AVAILABILITY_SECONDS:
		return _available[1]
	from gi.repository import GLib

	try:
		_call("Get", "(v)", GLib.Variant("(ss)", (INTERFACE, "Version")), PROPERTIES_INTERFACE)
		answered = True
	except NotAvailable as e:
		log.debug(f"Linda's GNOME Shell extension does not answer: {e}")
		answered = False
	_available = (now, answered)
	return answered


def forget() -> None:
	"""Ask again whether the extension answers the next time it is needed."""
	global _available
	_available = None


def windows() -> list[ShellWindow]:
	"""Every window GNOME Shell manages, the bottom of the stack first."""
	(found,) = _callWithAccess("GetWindows", "(aa{sv})")
	return [ShellWindow.fromVariant(values) for values in found]


def pointer() -> tuple[int, int]:
	"""Where the pointer is on the screen."""
	x, y = _callWithAccess("GetPointer", "(ii)")
	return x, y


def matchWindow(
	candidates: list[ShellWindow],
	pid: int,
	title: str,
	size: tuple[int, int] | None,
) -> ShellWindow | None:
	"""The window of process pid that is the top-level accessible titled title, of size, or None.

	A process may have several: one of the same title is preferred, then one of the same size, then a main
	window to a menu or a tooltip, then the focused one, then the visible one, then the uppermost."""
	ours = [window for window in candidates if window.pid == pid]
	if not ours:
		return _matchSandboxedWindow(candidates, title, size)

	def sizeMatches(window: ShellWindow) -> bool:
		return size is not None and any(sameSize(rect, size) for rect in window.rects)

	# Uppermost last, so that max picks it among equals.
	ranked = max(
		enumerate(ours),
		key=lambda item: (
			bool(title) and item[1].title == title,
			sizeMatches(item[1]),
			item[1].windowType in _MAIN_WINDOW_TYPES,
			item[1].focused,
			item[1].visible,
			item[0],
		),
	)
	return ranked[1]


def _matchSandboxedWindow(
	candidates: list[ShellWindow],
	title: str,
	size: tuple[int, int] | None,
) -> ShellWindow | None:
	"""The window of a top-level whose process GNOME Shell has no window of, as a Flatpak program's: it
	reaches AT-SPI through the sandbox's xdg-dbus-proxy, whose process is not the program's. The window is
	then the only visible one of the same title and size, or of the same title alone; None when no visible
	window, or more than one, has them, rather than one that might put the pointer over another program's.
	A hidden window is never taken: the pointer would be over whatever covers it."""
	if not title:
		return None
	titled = [window for window in candidates if window.visible and window.title == title]
	sized = [
		window for window in titled if size is not None and any(sameSize(rect, size) for rect in window.rects)
	]
	if sized:
		return sized[0] if len(sized) == 1 else None
	return titled[0] if len(titled) == 1 else None


def spaceOrigin(window: ShellWindow, topLevel: tuple[int, int, int, int] | None) -> tuple[int, int]:
	"""Where on the screen the corner of the space AT-SPI gives window's positions in is.

	topLevel is the top-level accessible's own x, y, width and height in that space, which is one of the
	window's rectangles where it is as large as one, and the space's corner is then as far from that
	rectangle's as the top-level says: GTK 4 and Firefox measure from the frame, GTK 3 from the buffer, its
	top-level at 0, 0, and Chromium from 10 pixels out from the corner of its buffer, its top-level at 10,
	10 (under GNOME Shell 51). Where it is smaller than the frame, it is the content under a title bar the
	program or GNOME Shell draws, as wide as the side borders on the left, the right and the bottom.
	"""
	frameX, frameY, frameWidth, frameHeight = window.frame
	if topLevel is None:
		return frameX, frameY
	x, y, width, height = topLevel
	for rect in window.rects:
		if sameSize(rect, (width, height)):
			return rect[0] - x, rect[1] - y
	left = top = 0
	if 0 < width < frameWidth and 0 < height < frameHeight:
		left = (frameWidth - width) // 2
		top = max(frameHeight - height - left, 0)
	return frameX + left - x, frameY + top - y


def toScreen(origin: tuple[int, int], x: int, y: int) -> tuple[int, int]:
	return origin[0] + x, origin[1] + y


def windowAt(candidates: list[ShellWindow], x: int, y: int) -> ShellWindow | None:
	"""The uppermost visible window at x, y on the screen."""
	for window in reversed(candidates):
		if window.visible and window.contains(x, y):
			return window
	return None


def _client():
	from linuxPlatform.atspi import client

	return client.client


def _extents(node) -> tuple[int, int, int, int] | None:
	from linuxPlatform.atspi.client import NodeGone

	try:
		extents = _client().extents(node)
	except NodeGone:
		return None
	return tuple(extents) if extents else None


class _Colours:
	"""The colours under the pointer the extension gave, each at the place it gave with it, asked for from
	PointerWatch's thread as the pointer moves, without waiting, so that audio coordinates on NVDA's main
	thread find the colour at a mouse event's place without asking GNOME Shell there."""

	def __init__(self) -> None:
		self._condition = threading.Condition()
		#: (x, y, (red, green, blue), when given).
		self._samples: deque[tuple[int, int, tuple[int, int, int], float]] = deque(maxlen=COLOUR_SAMPLES)
		#: The places asked for and not yet answered, with when.
		self._asked: dict[tuple[int, int], float] = {}

	def asking(self, x: int, y: int) -> float:
		now = time.monotonic()
		with self._condition:
			for place, when in list(self._asked.items()):
				if now - when > COLOUR_AGE_SECONDS:
					del self._asked[place]
			self._asked[(x, y)] = now
		return now

	def answered(
		self,
		asked: tuple[int, int],
		since: float,
		at: tuple[int, int] | None,
		rgb: tuple[int, int, int] | None,
	) -> None:
		"""The answer to the question for asked, put since; at and rgb None when it failed. An answer later
		than COLOUR_AGE_SECONDS is dropped."""
		now = time.monotonic()
		with self._condition:
			if self._asked.get(asked) == since:
				del self._asked[asked]
			if at is not None and rgb is not None and now - since <= COLOUR_AGE_SECONDS:
				self._samples.append((at[0], at[1], rgb, now))
			self._condition.notify_all()

	def at(self, x: int, y: int, wait: float = COLOUR_WAIT_SECONDS) -> tuple[int, int, int] | None:
		"""The colour the extension gave at x, y no longer than COLOUR_AGE_SECONDS ago; waited for up to
		wait while a question for that place is unanswered, and None otherwise."""

		def found() -> tuple[int, int, int] | None:
			now = time.monotonic()
			for sampleX, sampleY, rgb, when in reversed(self._samples):
				if (sampleX, sampleY) == (x, y) and now - when <= COLOUR_AGE_SECONDS:
					return rgb
			return None

		with self._condition:
			rgb = found()
			if rgb is None and (x, y) in self._asked:
				self._condition.wait_for(lambda: found() is not None or (x, y) not in self._asked, wait)
				rgb = found()
			return rgb

	def clear(self) -> None:
		with self._condition:
			self._samples.clear()
			self._asked.clear()
			self._condition.notify_all()


_colours = _Colours()


def colourAt(x: int, y: int) -> tuple[int, int, int] | None:
	"""The red, green and blue under the pointer at x, y on the screen, as the extension gave them as the
	pointer moved there; None when it gave none there, or none in time, without asking GNOME Shell."""
	return _colours.at(x, y)


class PointerWatch:
	"""Hears the pointer's moves from the extension, on a thread of its own, and hands each place to
	onMove there.

	The extension is asked for them every WATCH_RETRY_SECONDS, so that one enabled after Linda started is
	found, and one enabled again is asked again: GNOME Shell disables its extensions while the screen is
	locked and enables them anew as it is unlocked, and an extension enabled anew knows of no watcher. It
	is asked at once when it says it is Ready, from version 3, and when GNOME Shell's name changes hands,
	as GNOME Shell restarting. Asking again is harmless. The extension stops sending when Linda leaves the
	bus, and when linda-keyd lets go of the keyboard, which ends Linda's access; asking again gets it anew.
	Refused access, Linda asks a few times sooner: linda-keyd may not hold the keyboard yet, and an
	extension just enabled may not have found linda-keyd.
	"""

	def __init__(
		self, onMove: Callable[[int, int], object], wantsColour: Callable[[], bool] | None = None
	) -> None:
		"""wantsColour: whether the colour under the pointer is wanted now, asked as each move comes; it
		is then asked of the extension without waiting, for colourAt."""
		from gi.repository import GLib

		self._onMove = onMove
		self._wantsColour = wantsColour
		self._context = GLib.MainContext.new()
		self._loop = GLib.MainLoop.new(self._context, False)
		self._thread = threading.Thread(target=self._run, name="lindaShellPointer", daemon=True)
		self._retry = None
		self.watching = False
		#: Whether the extension was last found without the moves, which is said once.
		self._toldMissing = False
		#: Refusals in a row, since the extension or its access may last have changed.
		self._refusals = 0

	def start(self) -> None:
		self._thread.start()

	def stop(self) -> None:
		from gi.repository import GLib

		if not self._thread.is_alive():
			return
		source = GLib.idle_source_new()
		source.set_callback(lambda *args: self._loop.quit() or GLib.SOURCE_REMOVE)
		source.attach(self._context)
		self._thread.join(WATCH_STOP_SECONDS)

	def _run(self) -> None:
		from gi.repository import Gio

		self._context.push_thread_default()
		subscriptions = []
		bus = None
		try:
			bus = _bus()
			subscriptions.append(
				bus.signal_subscribe(
					BUS_NAME,
					INTERFACE,
					"PointerMoved",
					OBJECT_PATH,
					None,
					Gio.DBusSignalFlags.NONE,
					self._onMoved,
				)
			)
			subscriptions.append(
				bus.signal_subscribe(
					BUS_NAME,
					INTERFACE,
					"Ready",
					OBJECT_PATH,
					None,
					Gio.DBusSignalFlags.NONE,
					self._onReady,
				)
			)
			subscriptions.append(
				bus.signal_subscribe(
					DBUS_NAME,
					DBUS_NAME,
					"NameOwnerChanged",
					DBUS_PATH,
					BUS_NAME,
					Gio.DBusSignalFlags.NONE,
					self._onOwnerChanged,
				)
			)
			self._watch()
			self._loop.run()
		except Exception:
			log.exception("The mouse stopped being followed through Linda's GNOME Shell extension")
		finally:
			self._cancelRetry()
			if self.watching:
				try:
					_call("UnwatchPointer", "()")
				except NotAvailable:
					pass
				self.watching = False
			for subscription in subscriptions:
				bus.signal_unsubscribe(subscription)
			self._context.pop_thread_default()

	def _watch(self) -> None:
		from gi.repository import GLib

		self._cancelRetry()
		try:
			(version,) = _call(
				"Get", "(v)", GLib.Variant("(ss)", (INTERFACE, "Version")), PROPERTIES_INTERFACE
			)
			if version < WATCH_VERSION:
				raise NotAvailable(f"the extension is version {version}, which sends no moves")
			_callWithAccess("WatchPointer", "()")
		except AccessDenied as e:
			self.watching = False
			_colours.clear()
			self._refusals += 1
			if self._refusals == WATCH_SOON_TIMES:
				log.info(f"Mouse tracking waits for access to Linda's GNOME Shell extension: {e}")
			soon = self._refusals < WATCH_SOON_TIMES
			self._scheduleRetry(WATCH_SOON_SECONDS if soon else WATCH_RETRY_SECONDS)
			return
		except NotAvailable as e:
			self.watching = False
			if not self._toldMissing:
				self._toldMissing = True
				log.info(f"Mouse tracking waits for Linda's GNOME Shell extension, version 2 or later: {e}")
			self._scheduleRetry()
			return
		if not self.watching:
			log.info("The mouse is followed through Linda's GNOME Shell extension")
		self.watching = True
		self._toldMissing = False
		self._refusals = 0
		# Asked again, in case it was enabled anew since.
		self._scheduleRetry()

	def _scheduleRetry(self, seconds: float | None = None) -> None:
		from gi.repository import GLib

		self._retry = GLib.timeout_source_new(
			int(1000 * (WATCH_RETRY_SECONDS if seconds is None else seconds))
		)
		self._retry.set_callback(self._onRetry)
		self._retry.attach(self._context)

	def _onRetry(self, *args) -> bool:
		self._retry = None
		self._watch()
		return False

	def _cancelRetry(self) -> None:
		if self._retry is not None:
			self._retry.destroy()
			self._retry = None

	def _onOwnerChanged(self, _connection, _sender, _path, _interface, _signal, parameters) -> None:
		_name, _old, new = parameters.unpack()
		self.watching = False
		self._refusals = 0
		_colours.clear()
		forget()
		if new:
			self._watch()
		else:
			self._cancelRetry()
			self._scheduleRetry()

	def _onReady(self, *args) -> None:
		self._refusals = 0
		self._watch()

	def _onMoved(self, connection, _sender, _path, _interface, _signal, parameters) -> None:
		x, y = parameters.unpack()
		try:
			if self._wantsColour is not None and self._wantsColour():
				self._askColour(connection, x, y)
		except Exception:
			log.exception("Asking for the colour under the pointer")
		try:
			self._onMove(x, y)
		except Exception:
			log.exception("Handing the pointer's move to NVDA")

	def _askColour(self, connection, x: int, y: int) -> None:
		"""Ask the extension for the colour under the pointer, at x, y as it moved there, without waiting:
		the answer comes on this thread."""
		from gi.repository import Gio, GLib

		since = _colours.asking(x, y)

		def done(bus, result) -> None:
			try:
				atX, atY, red, green, blue = bus.call_finish(result).unpack()
			except GLib.Error as e:
				log.debug(f"Linda's GNOME Shell extension gave no colour under the pointer: {e.message}")
				_colours.answered((x, y), since, None, None)
				if Gio.DBusError.get_remote_error(e) == ACCESS_DENIED:
					# What it gave before access ended is forgotten too.
					_colours.clear()
				return
			_colours.answered((x, y), since, (atX, atY), (red, green, blue))

		connection.call(
			BUS_NAME,
			OBJECT_PATH,
			INTERFACE,
			"GetPointerColor",
			None,
			GLib.VariantType("(iiyyy)"),
			Gio.DBusCallFlags.NO_AUTO_START,
			TIMEOUT_MS,
			None,
			done,
		)


def shellNodeAt(x: int, y: int):
	"""GNOME Shell's own object deepest at x, y on the screen, such as an item of its top bar, its
	overview, quick settings or notifications, with the shell's stage and the panel under it as large as
	the screen, as (node, stage, screenPanel); None where the shell draws nothing of its own there, but
	only the windows of programs, whose objects are their own accessibles'.

	The point is looked for among each object's children, the uppermost first, which GNOME Shell lists
	last. Its own answer to which child is at a point takes the first that holds it, the overview's
	panel as large as the screen rather than the top bar above it; and the stage's own extents are not
	where it is. The window group, where programs' windows are, is passed by.
	"""
	from linuxPlatform.atspi import handler
	from linuxPlatform.atspi.client import NodeGone

	c = _client()
	for app in handler.applications():
		try:
			if c.isHung(app.busName) or c.toolkit(app) != SHELL_TOOLKIT:
				continue
			stages = c.children(app)
		except NodeGone:
			continue
		for stage in stages:
			chain = []
			node = stage
			try:
				for _ in range(64):
					node = _childAt(c, node, x, y)
					if node is None:
						break
					chain.append(node)
			except NodeGone:
				continue
			# Under GNOME Shell 51 a point over a program's window reaches only the panel as large as the
			# screen.
			if len(chain) >= 2:
				return chain[-1], stage, chain[0]
	return None


def _childAt(c, node, x: int, y: int, depth: int = 0):
	"""node's uppermost shown child holding x, y on the screen, not the window group; None for none.

	A child with no size, as the layer GNOME Shell 51 keeps quick settings and the notification list in,
	holds the point when something in it does."""
	from linuxPlatform.atspi.client import NodeGone

	children = c.children(node)[:MAX_SHELL_CHILDREN]
	for child in reversed(children):
		try:
			# The client gives no extents for an object with no size.
			extents = c.extents(child)
			left, top, width, height = extents or (0, 0, 0, 0)
			sizeless = width <= 0 and height <= 0
			if not sizeless and not (left <= x < left + width and top <= y < top + height):
				continue
			if "showing" not in c.states(child) or c.name(child) in _WINDOW_GROUP_NAMES:
				continue
			if sizeless and (depth >= MAX_SIZELESS_DEPTH or _childAt(c, child, x, y, depth + 1) is None):
				continue
		except NodeGone:
			continue
		return child
	return None


def screenPoint(node, x: int, y: int) -> tuple[int, int]:
	"""The place on the screen of x, y in the space AT-SPI gives node's positions in, which is its
	top-level window's, or the screen itself for GNOME Shell's own objects.

	:raise LookupError: node is in no window GNOME Shell has.
	:raise NotAvailable: the extension does not answer.
	"""
	from linuxPlatform.atspi.client import NodeGone

	c = _client()
	try:
		if c.toolkit(node) == SHELL_TOOLKIT:
			return x, y
		topLevel = c.topLevel(node)
		if topLevel is None:
			raise LookupError("the object is in no window")
		pid = c.processID(topLevel)
		title = c.name(topLevel)
	except NodeGone as e:
		raise LookupError(str(e)) from None
	extents = _extents(topLevel)
	window = matchWindow(windows(), pid, title, extents[2:] if extents else None)
	if window is None:
		raise LookupError(f"GNOME Shell has no window of process {pid}")
	return toScreen(spaceOrigin(window, extents), x, y)


def windowPoint(x: int, y: int):
	"""The top-level accessible uppermost at x, y on the screen, and the point in the space AT-SPI gives
	its positions in, as (node, x, y); None when no window there is one AT-SPI has. A menu, popup or
	tooltip window is one AT-SPI has only when a top-level of its program has its title or size.

	:raise NotAvailable: the extension does not answer.
	"""
	from linuxPlatform.atspi import handler
	from linuxPlatform.atspi.client import NodeGone

	shown = windows()
	window = windowAt(shown, x, y)
	if window is None:
		return None
	c = _client()
	candidates = []
	# Programs whose process has no window, as a Flatpak program's xdg-dbus-proxy: looked through for a
	# top-level of the window's title when no program's process is the window's.
	sandboxed = []
	windowProcesses = {shownWindow.pid for shownWindow in shown}
	for app in handler.applications():
		try:
			if c.isHung(app.busName):
				continue
			pid = c.processID(app)
			if pid == window.pid:
				candidates.extend(c.children(app))
			elif pid not in windowProcesses:
				sandboxed.append(app)
		except NodeGone:
			continue
	if not candidates and window.title:
		for app in sandboxed:
			try:
				candidates.extend(node for node in c.children(app) if c.name(node) == window.title)
			except NodeGone:
				continue

	def rank(node) -> tuple[bool, bool, bool]:
		try:
			name = c.name(node)
			states = c.states(node)
		except NodeGone:
			return (False, False, False)
		extents = _extents(node)
		size = extents[2:] if extents else None
		sizeMatches = size is not None and any(sameSize(rect, size) for rect in window.rects)
		return (bool(name) and name == window.title, sizeMatches, "active" in states)

	if not candidates:
		return None
	topLevel = max(candidates, key=rank)
	if window.windowType not in _MAIN_WINDOW_TYPES and not any(rank(topLevel)[:2]):
		# A menu or popup of the program that it gives AT-SPI nothing for, as Telegram's context menu of a
		# message: its main window's objects are not under the point.
		return None
	origin = spaceOrigin(window, _extents(topLevel))
	return topLevel, x - origin[0], y - origin[1]
