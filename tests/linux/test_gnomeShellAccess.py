"""Who the GNOME Shell extension answers: only the program linda-keyd is capturing the keyboard for, until it
no longer is.

The parts are the real ones, each in its own process: the extension's access.js and service.js under gjs, with
a pretend shell behind them; linda-keyd's server, core and bus service (keyd-access-peer), with a synthetic
keyboard and every caller admitted; and, in the last test, Linda's own client. The session and system buses
are private to the test. GNOME Shell itself, extension.js, logind and polkit are not covered here.

	nix develop . -c bash -c 'meson devenv -C build --workdir "$PWD" tests/linux/rig python3 -m pytest -q tests/linux/test_gnomeShellAccess.py'
"""

import contextlib
import json
import os
import shutil
import socket
import struct
import subprocess
import textwrap
import threading
import time
from pathlib import Path

import harness
import pytest

gi = pytest.importorskip("gi")
from gi.repository import Gio, GLib

ROOT = Path(__file__).resolve().parents[2]
EXTENSION = ROOT / "gnome-shell-extension" / "linda@getlinda.github.io"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "gnomeShellService.js"
SHELL = "org.gnome.Shell"
PATH = "/org/gnome/Shell/Extensions/Linda"
INTERFACE = "org.gnome.Shell.Extensions.Linda"
DENIED = f"{INTERFACE}.Error.AccessDenied"
KEYD = "io.github.mudb0y.linda.keyd"
HELLO, START, STOP, HEARTBEAT, CONFIRM = 0x01, 0x02, 0x03, 0x05, 0x0B
WELCOME, RELEASED, DEVICE, CONFIRMED = 0x81, 0x85, 0x86, 0x8D
FEATURE_CONFIRM = 64
#: Seconds anything here may take: many times what it does.
BOUND = 5.0


def peerProgram() -> Path:
	build = os.environ.get("LINDA_KEYD_ACCESS_PEER") or os.path.join(
		os.environ.get("MESON_BUILD_ROOT", ROOT / "build"), "engine", "keyd", "keyd-access-peer"
	)
	if not Path(build).exists():
		pytest.fail(f"build it first: ninja -C build engine/keyd/keyd-access-peer (looked for {build})")
	return Path(build)


def until(condition, what: str):
	deadline = time.monotonic() + BOUND
	while not (value := condition()):
		assert time.monotonic() < deadline, f"not in {BOUND} s: {what}"
		time.sleep(0.01)
	return value


class Keyboard:
	"""A client of linda-keyd, written from protocol.hpp, that keeps itself alive."""

	def __init__(self, path: Path, capture: bool = True) -> None:
		self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
		self._socket.settimeout(BOUND)
		self._socket.connect(str(path))
		self._socket.send(struct.pack("<BHI", HELLO, 1, FEATURE_CONFIRM))
		welcome = self.expect(WELCOME)
		assert struct.unpack_from("<I", welcome, 3)[0] == FEATURE_CONFIRM
		self._closed = threading.Event()
		threading.Thread(target=self._beat, daemon=True).start()
		if capture:
			self.start()

	def _beat(self) -> None:
		while not self._closed.wait(0.2):
			with contextlib.suppress(OSError):
				self._socket.send(struct.pack("<BI", HEARTBEAT, 1))

	def expect(self, kind: int) -> bytes:
		while True:
			packet = self._socket.recv(512)
			assert packet, "linda-keyd hung up"
			if packet[0] == kind:
				return packet

	def start(self) -> None:
		self._socket.send(bytes([START]))
		self.expect(DEVICE)

	def stop(self) -> None:
		self._socket.send(bytes([STOP]))
		self.expect(RELEASED)

	def confirm(self, value: bytes) -> bool:
		self._socket.send(struct.pack("<BI16s", CONFIRM, 9, value))
		_kind, tag, outcome = struct.unpack("<BIB", self.expect(CONFIRMED))
		assert tag == 9
		return outcome == 1

	def close(self) -> None:
		self._closed.set()
		self._socket.close()


class Caller:
	"""A program on the session bus."""

	def __init__(self, address: str) -> None:
		self.bus = Gio.DBusConnection.new_for_address_sync(
			address,
			Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
			None,
			None,
		)
		self.moves: list[tuple[int, int]] = []
		self.bus.signal_subscribe(
			SHELL,
			INTERFACE,
			"PointerMoved",
			PATH,
			None,
			Gio.DBusSignalFlags.NONE,
			lambda *args: self.moves.append(args[5].unpack()),
		)

	def call(self, method: str, *, path: str = PATH, interface: str = INTERFACE, args=None):
		"""What the extension answers, or its error's name."""
		try:
			reply = self.bus.call_sync(
				SHELL, path, interface, method, args, None, Gio.DBusCallFlags.NONE, int(BOUND * 1000), None
			).unpack()
		except GLib.Error as e:
			return Gio.DBusError.get_remote_error(e) or e.message
		return reply[0] if len(reply) == 1 else reply

	def callLater(self, method: str) -> list:
		"""The list the answer is put in as it comes."""
		answers: list = []
		threading.Thread(target=lambda: answers.append(self.call(method)), daemon=True).start()
		return answers

	def request(self) -> bytes:
		value = self.call("RequestAccess")
		assert isinstance(value, list), value
		assert len(value) == 16
		return bytes(value)

	def close(self) -> None:
		if not self.bus.is_closed():
			self.bus.close_sync(None)


class Desktop:
	def __init__(self, work: Path) -> None:
		self.work = work
		self.socket = work / "keyd"
		self._running: list[subprocess.Popen] = []
		self._closing: list = []
		self.sessionBus = self._bus()
		self.systemBus = self._bus()
		self.environment = {
			**os.environ,
			"DBUS_SESSION_BUS_ADDRESS": self.sessionBus,
			"DBUS_SYSTEM_BUS_ADDRESS": self.systemBus,
		}
		self.startKeyd()
		gjs = shutil.which("gjs")
		assert gjs, "the extension's side needs gjs"
		self._run([gjs, "-m", str(FIXTURE), str(EXTENSION)])
		self.control = self.caller()
		# It learns of linda-keyd a moment after it starts.
		self.untilKeydIsKnown()

	def _run(self, command: list[str], ready: str = "ready") -> subprocess.Popen:
		process = subprocess.Popen(
			command, env=self.environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
		)
		self._running.append(process)
		assert process.stdout.readline().strip() == ready
		return process

	def _bus(self) -> str:
		process = subprocess.Popen(
			["dbus-daemon", "--session", "--nofork", "--nopidfile", "--print-address"],
			stdout=subprocess.PIPE,
			text=True,
		)
		self._running.append(process)
		return process.stdout.readline().strip()

	def startKeyd(self) -> None:
		self.keyd = self._run([str(peerProgram()), str(self.socket)])

	def untilKeydIsKnown(self) -> None:
		until(lambda: self.control.call("RequestAccess") != DENIED, "the extension knows linda-keyd")

	def event(self, line: str) -> None:
		self.keyd.stdin.write(line + "\n")
		self.keyd.stdin.flush()
		assert self.keyd.stdout.readline().strip() == "done"

	def do(self, line: str) -> str:
		return self.control.call(
			"Do", path="/test", interface="org.linda.Test", args=GLib.Variant("(s)", (line,))
		)

	def caller(self) -> Caller:
		caller = Caller(self.sessionBus)
		self._closing.append(caller)
		return caller

	def keyboard(self, capture: bool = True) -> Keyboard:
		keyboard = Keyboard(self.socket, capture)
		self._closing.append(keyboard)
		return keyboard

	def granted(self) -> tuple[Caller, Keyboard]:
		caller, keyboard = self.caller(), self.keyboard()
		grant(caller, keyboard)
		return caller, keyboard

	def close(self) -> None:
		for item in self._closing:
			item.close()
		for process in reversed(self._running):
			process.kill()
			process.wait()


def grant(caller: Caller, keyboard: Keyboard) -> None:
	assert keyboard.confirm(caller.request())
	assert caller.call("CompleteAccess") is True
	assert caller.call("GetPointer") == (10, 20)


def pumped(condition) -> bool:
	"""condition, once the signals that have come are taken in."""
	while GLib.MainContext.default().iteration(False):
		pass
	return condition()


def assertNothingFor(caller: Caller) -> None:
	for method in ("GetWindows", "GetPointer", "WatchPointer", "UnwatchPointer", "GetPointerColor"):
		assert caller.call(method) == DENIED, method


@pytest.fixture
def desktop(tmp_path: Path):
	it = Desktop(tmp_path)
	try:
		yield it
	finally:
		it.close()


@pytest.mark.rigSession("x11")
def test_onlyTheProgramTheKeyboardIsCapturedForIsAnswered(desktop: Desktop):
	linda, stranger, keyboard = desktop.caller(), desktop.caller(), desktop.keyboard()
	assertNothingFor(linda)
	value, strangers = linda.request(), stranger.request()
	assert value != strangers
	assert keyboard.confirm(value)
	# The stranger's own value was not confirmed, though Linda's was meanwhile.
	assert stranger.call("CompleteAccess") is False
	assertNothingFor(stranger)
	assert linda.call("CompleteAccess") is True
	assert linda.call("GetWindows")[0]["title"] == "Secret"
	assert linda.call("GetPointer") == (10, 20)
	assertNothingFor(stranger)
	assert stranger.call("CompleteAccess") is False

	# Moves go to who has access alone.
	assert linda.call("WatchPointer") == ()
	assert stranger.call("WatchPointer") == DENIED
	desktop.do("move 30 40")
	until(lambda: pumped(lambda: linda.moves), "Linda hears of a move")
	assert linda.moves == [(30, 40)]
	assert stranger.moves == []


@pytest.mark.rigSession("x11")
def test_aValueCountsOnceForItsCallerWhileItIsFresh(desktop: Desktop):
	linda, other, keyboard = desktop.caller(), desktop.caller(), desktop.keyboard()
	assert linda.call("CompleteAccess") is False, "nothing was requested"
	linda.request()
	assert linda.call("CompleteAccess") is False, "it was not confirmed"

	# Confirmed, but asked about by a caller it was not given to.
	other.request()
	assert keyboard.confirm(linda.request())
	assert other.call("CompleteAccess") is False
	assert linda.call("CompleteAccess") is True

	# A second caller cannot use a value that was used, nor one a newer took the place of.
	first = other.request()
	other.request()
	assert keyboard.confirm(first)
	assert other.call("CompleteAccess") is False

	assert keyboard.confirm(other.request())
	time.sleep(5.2)
	assert other.call("CompleteAccess") is False, "it was too old"
	assertNothingFor(other)


@pytest.mark.rigSession("x11")
def test_aClientThatIsNotCapturingConfirmsNothing(desktop: Desktop):
	linda, keyboard = desktop.caller(), desktop.keyboard(capture=False)
	assert not keyboard.confirm(linda.request())
	assert linda.call("CompleteAccess") is False
	assertNothingFor(linda)


@pytest.mark.rigSession("x11")
@pytest.mark.parametrize("ending", ["stop", "disconnect", "session", "restart", "lock"])
def test_accessEndsWithTheCaptureAndDoesNotComeBackByItself(desktop: Desktop, ending: str):
	linda, keyboard = desktop.granted()
	assert linda.call("WatchPointer") == ()
	pixel = linda.callLater("GetPointerColor")
	until(lambda: json.loads(desktop.do("state"))["reads"] == 1, "the pixel is being read")

	if ending == "stop":
		keyboard.stop()
	elif ending == "disconnect":
		keyboard.close()
	elif ending == "session":
		desktop.event("away")
	elif ending == "restart":
		desktop.keyd.kill()
		desktop.keyd.wait()
	else:
		desktop.do("lock")
	if ending == "lock":
		# Nothing of the extension is on the bus while the screen is locked.
		assert linda.call("GetPointer") == "org.freedesktop.DBus.Error.UnknownMethod"
	else:
		until(lambda: linda.call("GetPointer") == DENIED, "access ended")
		assertNothingFor(linda)
	assert not json.loads(desktop.do("state"))["watching"]

	# Back as it was, short of asking for access again.
	if ending == "stop":
		keyboard.start()
	elif ending == "session":
		desktop.event("front")
		keyboard.expect(DEVICE)
	else:
		if ending == "restart":
			desktop.startKeyd()
		elif ending == "lock":
			desktop.do("unlock")
			desktop.untilKeydIsKnown()
		if ending != "lock":
			keyboard = desktop.keyboard()
			desktop.untilKeydIsKnown()
	assertNothingFor(linda)
	linda.moves.clear()
	desktop.do("move 50 60")
	desktop.do("move 10 20")
	assert pumped(lambda: linda.moves == [])

	# The pixel asked for under the old access is not answered under a new one.
	grant(linda, keyboard)
	desktop.do("color")
	until(lambda: pixel, "the pending pixel is answered")
	assert pixel == [DENIED]
	fresh = linda.callLater("GetPointerColor")
	until(lambda: json.loads(desktop.do("state"))["reads"] == 1, "the pixel is being read")
	desktop.do("color")
	until(lambda: fresh, "a pixel is answered")
	assert fresh == [(10, 20, 1, 2, 3)]


@pytest.mark.rigSession("x11")
def test_accessEndsAsItsHolderLeavesTheBus(desktop: Desktop):
	linda, _keyboard = desktop.granted()
	assert linda.call("WatchPointer") == ()
	linda.close()
	until(lambda: not json.loads(desktop.do("state"))["watching"], "nobody is told of moves")
	assertNothingFor(desktop.caller())


@pytest.mark.rigSession("x11")
def test_withoutLindaKeydNobodyGetsAccess(desktop: Desktop):
	desktop.keyd.kill()
	desktop.keyd.wait()
	linda = desktop.caller()
	until(lambda: linda.call("RequestAccess") == DENIED, "no values are given out")
	assertNothingFor(linda)
	# Another program that takes linda-keyd's place in the user's session is not on the system bus.
	Caller(desktop.sessionBus).bus.call_sync(
		"org.freedesktop.DBus",
		"/org/freedesktop/DBus",
		"org.freedesktop.DBus",
		"RequestName",
		GLib.Variant("(su)", (KEYD, 4)),
		None,
		Gio.DBusCallFlags.NONE,
		-1,
		None,
	)
	time.sleep(0.2)
	assert linda.call("RequestAccess") == DENIED


@pytest.mark.rigSession("x11")
def test_lindaGetsAccessByItselfAndAgainAfterItEnded(desktop: Desktop, tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		textwrap.dedent(
			f"""
			import gc
			import time

			from linuxPlatform import inputHook, shellWindows
			from linuxPlatform.keys import kernel, keydClient, waylandRoute

			def connect():
				features = keydClient.FEATURE_WAIT | keydClient.FEATURE_CONFIRM
				source = kernel.KernelKeySource(*keydClient.connect({str(desktop.socket)!r}, 5.0, features))
				source.start(lambda event: False, lambda: None)
				deadline = time.monotonic() + 5
				while not source.isHolding and time.monotonic() < deadline:
					time.sleep(0.01)
				return source

			def attempt(ask):
				try:
					return ask()
				except shellWindows.AccessDenied:
					return "denied"

			asked = []
			call = shellWindows._call
			shellWindows._call = lambda method, *args, **kwargs: asked.append(method) or call(method, *args, **kwargs)
			result = {{"without": attempt(shellWindows.pointer)}}
			inputHook._source = source = connect()
			result["first"] = shellWindows.pointer()
			asked.clear()
			result["titles"] = [window.title for window in shellWindows.windows()]
			result["askedAgain"] = list(asked)
			gc.collect()
			result["sameName"] = shellWindows._bus().get_unique_name() == shellWindows._bus().get_unique_name()
			source.stop()
			time.sleep(0.2)
			result["stopped"] = attempt(shellWindows.pointer)
			inputHook._source = source = connect()
			result["again"] = shellWindows.pointer()
			source.stop()
			result["wayland"] = bool(waylandRoute.WAYLAND_FEATURES & keydClient.FEATURE_CONFIRM)
			"""
		),
		env={
			"DBUS_SESSION_BUS_ADDRESS": desktop.sessionBus,
			"DBUS_SYSTEM_BUS_ADDRESS": desktop.systemBus,
		},
	)
	done.assertClean()
	assert done.value == {
		"without": "denied",
		"first": [10, 20],
		"titles": ["Secret"],
		"askedAgain": ["GetWindows"],
		"sameName": True,
		"stopped": "denied",
		"again": [10, 20],
		"wayland": True,
	}


def test_mouseTrackingGetsTheMovesAndAgainEachTimeAccessEnded(desktop: Desktop, tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		textwrap.dedent(
			f"""
			import time

			from gi.repository import GLib
			from linuxPlatform import inputHook, pointer, shellWindows
			from linuxPlatform.keys import kernel, keydClient

			# Longer than anything here waits, but where the extension says nothing as access ends.
			shellWindows.WATCH_RETRY_SECONDS = 30

			def connect():
				features = keydClient.FEATURE_WAIT | keydClient.FEATURE_CONFIRM
				source = kernel.KernelKeySource(*keydClient.connect({str(desktop.socket)!r}, 5.0, features))
				source.start(lambda event: False, lambda: None)
				return source

			def do(line):
				return shellWindows._bus().call_sync(
					"org.gnome.Shell", "/test", "org.linda.Test", "Do", GLib.Variant("(s)", (line,)), None, 0, 2000, None
				).unpack()[0]

			def heard(place, seconds=4.0):
				# The pointer goes there and back until the move is heard, as access may only be on its way.
				deadline = time.monotonic() + seconds
				while time.monotonic() < deadline:
					do("move 1 1")
					time.sleep(0.1)
					do("move %d %d" % place)
					time.sleep(0.1)
					if place in moves:
						return True
				return False

			moves = []
			watcher = pointer.ShellWatcher(lambda message, x, y, injected: moves.append((x, y)))
			watcher.start()
			result = {{"withoutKeyboard": heard((5, 5), 1.0)}}
			inputHook._source = source = connect()
			result["withKeyboard"] = heard((30, 40))
			do("lock")
			result["locked"] = heard((50, 60), 1.0)
			do("unlock")
			result["unlocked"] = heard((70, 80))
			# linda-keyd lets go, as in a session switch: nothing says so to NVDA, which asks again in time.
			shellWindows.WATCH_RETRY_SECONDS = 1
			watcher._watch._onReady()
			source.stop()
			time.sleep(0.3)
			result["released"] = heard((90, 91), 1.0)
			inputHook._source = source = connect()
			result["heldAgain"] = heard((92, 93))
			watcher.stop()
			result["stopped"] = heard((94, 95), 0.5)
			source.stop()
			"""
		),
		env={
			"DBUS_SESSION_BUS_ADDRESS": desktop.sessionBus,
			"DBUS_SYSTEM_BUS_ADDRESS": desktop.systemBus,
		},
	)
	done.assertClean()
	assert done.value == {
		"withoutKeyboard": False,
		"withKeyboard": True,
		"locked": False,
		"unlocked": True,
		"released": False,
		"heldAgain": True,
		"stopped": False,
	}


def test_theColourUnderTheMouseIsHeardWithAccessAndForgottenWithoutIt(desktop: Desktop, tmp_path: Path):
	done = harness.runChild(
		tmp_path,
		textwrap.dedent(
			f"""
			import time

			from gi.repository import GLib
			from linuxPlatform import inputHook, shellWindows
			from linuxPlatform.keys import kernel, keydClient

			def do(line):
				return shellWindows._bus().call_sync(
					"org.gnome.Shell", "/test", "org.linda.Test", "Do", GLib.Variant("(s)", (line,)), None, 0, 2000, None
				).unpack()[0]

			def until(condition, seconds=4.0):
				deadline = time.monotonic() + seconds
				while not condition() and time.monotonic() < deadline:
					time.sleep(0.02)
				return condition()

			def reads():
				import json

				return json.loads(do("state"))["reads"]

			features = keydClient.FEATURE_WAIT | keydClient.FEATURE_CONFIRM
			source = kernel.KernelKeySource(*keydClient.connect({str(desktop.socket)!r}, 5.0, features))
			source.start(lambda event: False, lambda: None)
			inputHook._source = source
			shellWindows.COLOUR_AGE_SECONDS = 30
			watch = shellWindows.PointerWatch(lambda x, y: None, lambda: True)
			watch.start()
			result = {{"watching": until(lambda: watch.watching)}}
			do("move 30 40")
			until(lambda: reads() == 1)
			do("color")
			result["colour"] = until(lambda: shellWindows.colourAt(30, 40))
			# One is being read as linda-keyd lets go: it is refused, and the one before it forgotten.
			do("move 50 60")
			until(lambda: reads() == 1)
			source.stop()
			time.sleep(0.3)
			do("color")
			result["forgotten"] = until(lambda: shellWindows.colourAt(30, 40) is None)
			result["pending"] = shellWindows.colourAt(50, 60)
			watch.stop()
			"""
		),
		env={
			"DBUS_SESSION_BUS_ADDRESS": desktop.sessionBus,
			"DBUS_SYSTEM_BUS_ADDRESS": desktop.systemBus,
		},
	)
	done.assertClean()
	assert done.value == {"watching": True, "colour": [1, 2, 3], "forgotten": True, "pending": None}
