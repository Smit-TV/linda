"""The pointer in a Wayland session, moved and clicked through linda-keyd's FEATURE_POINTER: the kernel
source's messages to the helper and what it makes of the answers, the pointer module's mouse_event,
SetCursorPos and button state on the source, the mapping of the screen's pixels onto the helper's axes,
and the click and button lock commands, which ask as they run whether the helper moves the pointer.

The helper's own side, what goes out on its virtual keyboard and when, is in the Rust tests of
engine/crates/keyd. Run under the rig:

	nix develop . -c bash -c 'meson devenv -C build --workdir "$PWD" tests/linux/rig python3 -m pytest -q tests/linux/test_waylandPointer.py'
"""

import textwrap
from pathlib import Path

import harness
import pytest

#: Variables a child gets so that only those a case names decide its session.
UNSET = dict.fromkeys(
	[
		"LINDA_SESSION_TYPE",
		"XDG_SESSION_TYPE",
		"XDG_CURRENT_DESKTOP",
		"WAYLAND_DISPLAY",
		"GAMESCOPE_WAYLAND_DISPLAY",
	]
)
WAYLAND = {**UNSET, "LINDA_SESSION_TYPE": "wayland"}
UNAVAILABLE = "Not available in this Wayland session."


def run(
	tmpPath: Path,
	code: str,
	env: dict[str, str | None] | None = None,
	prelude: str = "",
	ignoring: tuple[str, ...] = (),
) -> dict:
	done = harness.runChild(tmpPath, prelude + textwrap.dedent(code), env=env)
	done.assertClean(ignoring=ignoring)
	return done.value


#: A fake key source with the pointer, in the child, recording what it is asked.
FAKE_SOURCE = """
from linuxPlatform import inputHook
from linuxPlatform.keys import keydClient


class FakeSource:
	canPoint = True

	def __init__(self):
		self.sent = []
		self.down = set()

	def pointerMove(self, x, y):
		self.sent.append(["move", x, y])

	def pointerButton(self, button, down):
		self.sent.append(["button", button, down])
		(self.down.add if down else self.down.discard)(button)

	def isPointerButtonDown(self, button):
		return button in self.down


fake = FakeSource()
"""


@pytest.mark.rigSession("x11")
def test_theKernelSourceSendsThePointerOnlyOnceGrantedAndForgetsButtonsTheHelperReleased(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		import socket

		from linuxPlatform.keys import kernel, keydClient

		def welcome(features):
			return keydClient.Welcome(1, features, 0.1, 0.5, 2.0, 1.0)

		def drain(source):
			while source._commands:
				source._commands.popleft()()

		def received(peer):
			got = []
			peer.setblocking(False)
			while True:
				try:
					got.append(list(peer.recv(256)))
				except BlockingIOError:
					return got

		mine, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
		mine.setblocking(False)
		source = kernel.KernelKeySource(mine, welcome(keydClient.FEATURE_WAIT | keydClient.FEATURE_POINTER))
		result = {"canPoint": source.canPoint}
		source.pointerMove(100, 70000)
		source.pointerButton(keydClient.POINTER_LEFT, True)
		result["downAtOnce"] = source.isPointerButtonDown(keydClient.POINTER_LEFT)
		source.pointerButton(keydClient.POINTER_RIGHT, True)
		drain(source)
		result["sent"] = received(peer)
		# The right press is refused: it is not down after all.
		source._onMessage(keydClient.Pointed(3, keydClient.POINTED_REFUSED_STATE), 0.0)
		result["afterRefusal"] = [
			source.isPointerButtonDown(keydClient.POINTER_LEFT),
			source.isPointerButtonDown(keydClient.POINTER_RIGHT),
		]
		# The helper lets go, releasing every button.
		source._onMessage(keydClient.Released(keydClient.RELEASED_BACKGROUND), 0.0)
		result["afterRelease"] = source.isPointerButtonDown(keydClient.POINTER_LEFT)

		mine2, peer2 = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
		mine2.setblocking(False)
		without = kernel.KernelKeySource(mine2, welcome(keydClient.FEATURE_WAIT))
		without.pointerMove(1, 1)
		without.pointerButton(keydClient.POINTER_LEFT, True)
		drain(without)
		result["withoutFeature"] = [without.canPoint, received(peer2)]
		""",
	)
	assert value["canPoint"] is True
	assert value["downAtOnce"] is True
	assert value["sent"] == [
		# Tag 1, x 100, y beyond the desktop taken to its edge.
		[0x09, 1, 0, 0, 0, 100, 0, 0xFF, 0xFF],
		[0x0A, 2, 0, 0, 0, 1, 1],
		[0x0A, 3, 0, 0, 0, 2, 1],
	]
	assert value["afterRefusal"] == [True, False]
	assert value["afterRelease"] is False
	assert value["withoutFeature"] == [False, []]


#: In the child: a kernel source on a socket pair whose buffer the test fills, as a helper that stops
#: reading does, and what the helper's end has had of the pointer's messages.
BLOCKED_SOURCE = """
import os
import socket
import threading
import time

from linuxPlatform.keys import kernel, keydClient

FILLER = bytes(200)


def welcome():
	return keydClient.Welcome(1, keydClient.FEATURE_WAIT | keydClient.FEATURE_POINTER, 0.1, 0.5, 2.0, 1.0)


def connected():
	mine, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
	mine.setblocking(False)
	peer.setblocking(False)
	return kernel.KernelKeySource(mine, welcome()), mine, peer


def drain(source):
	while source._commands:
		source._commands.popleft()()


def fill(mine):
	\"\"\"Send until the connection takes no more, as when the helper does not read.\"\"\"
	while True:
		try:
			mine.send(FILLER)
		except BlockingIOError:
			return


def pointerMessages(peer):
	\"\"\"The POINTER_ messages the helper's end has, read as the helper reads again; the filler and the
	heartbeats left out.\"\"\"
	got = []
	while True:
		try:
			data = peer.recv(256)
		except BlockingIOError:
			return got
		if not data:
			got.append("closed")
			return got
		if data[0] in (0x09, 0x0A):
			got.append(list(data))
"""


@pytest.mark.rigSession("x11")
def test_aReleaseTheConnectionDidNotTakeGoesOnceItDoesAndAMoveWaitsBehindIt(tmp_path: Path):
	"""A click: the press goes and the helper says it is down, then the connection takes nothing more, as
	when the helper has stopped reading for a moment. The release waits, with a move behind it that would
	otherwise drag, and both go in order once the connection is writable again."""
	value = run(
		tmp_path,
		"""
		source, mine, peer = connected()
		source.pointerButton(keydClient.POINTER_LEFT, True)
		drain(source)
		source._onMessage(keydClient.Pointed(1, keydClient.POINTED_OUT), 0.0)
		result = {"press": pointerMessages(peer)}
		fill(mine)
		source.pointerButton(keydClient.POINTER_LEFT, False)
		source.pointerMove(10, 20)
		source.pointerMove(30, 40)
		drain(source)
		result["whileBlocked"] = [
			source.isPointerButtonDown(keydClient.POINTER_LEFT),
			[entry[0] for entry in source._pointQueue],
			source._lost,
		]
		# The helper reads again; the connection is writable, and what waited goes.
		result["afterReading"] = pointerMessages(peer)
		source._sendPointQueue()
		result["sent"] = pointerMessages(peer)
		result["after"] = [list(source._pointQueue), source._pointWaitingSince, source._lost]
		""",
		prelude=BLOCKED_SOURCE,
	)
	assert value["press"] == [[0x0A, 1, 0, 0, 0, 1, 1]]
	# NVDA has the button up as asked, and the release waits to go, with the last move behind it.
	assert value["whileBlocked"] == [False, ["button", "move"], False]
	assert value["afterReading"] == []
	assert value["sent"] == [
		[0x0A, 2, 0, 0, 0, 1, 0],
		# The move to 10, 20, tag 3, gave its place to the last one.
		[0x09, 4, 0, 0, 0, 30, 0, 40, 0],
	]
	assert value["after"] == [[], None, False]


@pytest.mark.rigSession("x11")
def test_unlockingAHeldButtonGoesThroughTheSourcesOwnLoopOnceTheConnectionIsWritable(tmp_path: Path):
	"""The left button lock: the press holds the button, then the unlock's release finds the connection
	full. The source's own loop goes on, and sends the release itself as the connection takes it again,
	without anything else to wake it."""
	value = run(
		tmp_path,
		"""
		source, mine, peer = connected()
		source.pointerButton(keydClient.POINTER_LEFT, True)
		drain(source)
		source._onMessage(keydClient.Pointed(1, keydClient.POINTED_OUT), 0.0)
		pointerMessages(peer)
		fill(mine)
		now = time.monotonic()
		source._lastEcho = source._nextBeat = now
		loop = threading.Thread(target=source._serve, daemon=True)
		loop.start()
		source.pointerButton(keydClient.POINTER_LEFT, False)
		time.sleep(0.3)
		result = {"queued": [entry[0] for entry in source._pointQueue], "loopAlive": loop.is_alive()}
		got = []
		deadline = time.monotonic() + 1.5
		while time.monotonic() < deadline and not got:
			got = pointerMessages(peer)
			time.sleep(0.02)
		result["sent"] = got
		result["queuedAfter"] = list(source._pointQueue)
		source._stopping = True
		os.write(source._wakeWrite, b"x")
		loop.join(2)
		result["lost"] = source._lost
		""",
		prelude=BLOCKED_SOURCE,
	)
	assert value["queued"] == ["button"]
	assert value["loopAlive"] is True
	assert value["sent"] == [[0x0A, 2, 0, 0, 0, 1, 0]]
	assert value["queuedAfter"] == []
	assert value["lost"] is False


@pytest.mark.rigSession("x11")
def test_aReleaseThatNeverGoesGivesTheHelperUpSoThatItReleasesTheButton(tmp_path: Path):
	"""While the connection takes nothing for as long as the helper waits on silence, the source gives
	the helper up and closes the connection, which makes the helper release every button it holds."""
	value = run(
		tmp_path,
		"""
		source, mine, peer = connected()
		source.pointerButton(keydClient.POINTER_RIGHT, True)
		drain(source)
		source._onMessage(keydClient.Pointed(1, keydClient.POINTED_OUT), 0.0)
		pointerMessages(peer)
		fill(mine)
		source.pointerButton(keydClient.POINTER_RIGHT, False)
		drain(source)
		since = source._pointWaitingSince
		result = {"before": source._pointerDue(since + 1.0) == since + 2.0, "lostBefore": source._lost}
		source._pointerDue(since + 2.0)
		result["lost"] = source._lost
		result["queue"] = list(source._pointQueue)
		closed = False
		while True:
			try:
				data = peer.recv(256)
			except BlockingIOError:
				break
			if not data:
				closed = True
				break
		result["closed"] = closed
		""",
		prelude=BLOCKED_SOURCE,
	)
	assert value["before"] is True
	assert value["lostBefore"] is False
	assert value["lost"] is True
	assert value["queue"] == []
	assert value["closed"] is True


@pytest.mark.rigSession("x11")
def test_everyPixelOfTheDesktopMapsOntoTheHelpersAxesAndBack(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		from linuxPlatform import pointer

		wrong = []
		for bounds in [(0, 0, 1920, 1080), (0, 0, 4480, 1440), (-1366, 0, 3286, 1080), (0, 0, 3, 2)]:
			left, top, width, height = bounds
			for x in range(left, left + width, max(1, width // 997)):
				hx, _ = pointer.toHelperRange(x, top, bounds)
				if not 0 <= hx <= 0xFFFF or pointer.fromHelperRange(hx, 0, bounds)[0] != x:
					wrong.append([bounds, x, hx])
			for y in [top, top + height - 1]:
				_, hy = pointer.toHelperRange(left, y, bounds)
				if pointer.fromHelperRange(0, hy, bounds)[1] != y:
					wrong.append([bounds, y, hy])
		result = {
			"wrong": wrong[:10],
			"offTheDesktop": [
				pointer.toHelperRange(-50, 99999, (0, 0, 1920, 1080)),
				pointer.toHelperRange(1920, 1080, (0, 0, 1920, 1080)),
			],
		}
		""",
	)
	assert value["wrong"] == []
	# Beyond the desktop is the middle of its edge pixel.
	assert value["offTheDesktop"] == [[17, 65505], [65518, 65505]]


@pytest.mark.rigSession("x11")
def test_aWaylandSessionMovesAndClicksThroughTheHelper(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		import winUser
		from linuxPlatform import NoLinuxImplementation, pointer

		result = {"canSendWithout": pointer.canSend()}
		try:
			winUser.setCursorPos(10, 10)
			result["withoutHelper"] = "sent"
		except NoLinuxImplementation as e:
			result["withoutHelper"] = str(e)
		inputHook.pointerSource = lambda: fake
		pointer.desktopBounds = lambda: (0, 0, 1920, 1080)
		result["canSend"] = pointer.canSend()
		winUser.setCursorPos(960, 540)
		result["position"] = winUser.getCursorPos()
		winUser.mouse_event(winUser.MOUSEEVENTF_MOVE, 5, -3, 0, 0)
		result["moved"] = winUser.getCursorPos()
		winUser.mouse_event(winUser.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
		result["leftLocked"] = bool(winUser.getKeyState(winUser.VK_LBUTTON) & 1 << 15)
		winUser.mouse_event(winUser.MOUSEEVENTF_LEFTUP | winUser.MOUSEEVENTF_RIGHTDOWN | winUser.MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
		result["leftAfter"] = bool(winUser.getKeyState(winUser.VK_LBUTTON) & 1 << 15)
		winUser.mouse_event(winUser.MOUSEEVENTF_MOVE | winUser.MOUSEEVENTF_ABSOLUTE, 32768, 0, 0, 0)
		result["absolute"] = winUser.getCursorPos()
		try:
			winUser.mouse_event(winUser.MOUSEEVENTF_MIDDLEDOWN | winUser.MOUSEEVENTF_WHEEL, 0, 0, 120, 0)
		except NoLinuxImplementation:
			result["wheel"] = "refused"
		result["sent"] = fake.sent
		result["swapped"] = pointer.buttonsSwapped()
		""",
		env=WAYLAND,
		prelude=FAKE_SOURCE,
		# Without the helper, and for the wheel, which it does not send.
		ignoring=("noLinuxImplementation",),
	)
	assert value["canSendWithout"] is False
	assert "linda-keyd does not move the pointer" in value["withoutHelper"]
	assert value["canSend"] is True
	assert value["position"] == [960, 540]
	assert value["moved"] == [965, 537]
	assert (value["leftLocked"], value["leftAfter"]) == (True, False)
	assert value["absolute"] == [960, 0]
	# The middle button still goes out with a wheel turn the helper cannot send.
	assert value["wheel"] == "refused"
	assert value["sent"] == [
		["move", 32785, 32798],
		["move", 32955, 32616],
		["button", 1, True],
		["button", 1, False],
		["button", 2, True],
		["button", 2, False],
		["move", 32768, 0],
		["button", 3, True],
	]
	# Asked of no X server, which on GNOME a first connection would start.
	assert value["swapped"] is False


@pytest.mark.rigSession("x11")
def test_theClickCommandsAskAsTheyRunWhetherTheHelperMovesThePointer(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		import languageHandler

		languageHandler.setLanguage("en")
		import NVDAHelper  # noqa: F401
		import globalCommands
		import platformFeatures
		import ui

		spoken = []
		ui.message = spoken.append
		commands = globalCommands.commands
		cls = globalCommands.GlobalCommands
		names = ["leftMouseClick", "rightMouseClick", "toggleLeftMouseButton", "toggleRightMouseButton"]
		result = {
			"described": [bool(getattr(cls, f"script_{n}").__doc__) for n in names],
			"bound": sorted(
				g for g, s in commands._gestureMap.items() if s.__name__[len("script_") :] in names
			),
		}
		commands.script_leftMouseClick(None)
		result["without"] = list(spoken)
		spoken.clear()
		inputHook.pointerSource = lambda: fake
		commands.script_leftMouseClick(None)
		commands.script_toggleRightMouseButton(None)
		commands.script_toggleRightMouseButton(None)
		result["with"] = list(spoken)
		result["sent"] = fake.sent
		# The scroll commands and the move to the navigator object stay unavailable: no wheel, and outside
		# GNOME, with its Linda extension, no object has a place on the screen in a Wayland session.
		spoken.clear()
		commands.script_mouseScrollUp(None)
		commands.script_moveMouseToNavigatorObject(None)
		result["others"] = list(spoken)
		""",
		env=WAYLAND,
		prelude=FAKE_SOURCE,
	)
	assert value["described"] == [True] * 4
	assert value["bound"], "the commands keep their keys"
	assert value["without"] == [UNAVAILABLE]
	assert value["with"] == ["Left click", "Right mouse button locked", "Right mouse button unlocked"]
	assert value["sent"] == [
		["button", 1, True],
		["button", 1, False],
		["button", 2, True],
		["button", 2, False],
	]
	assert value["others"] == [UNAVAILABLE, UNAVAILABLE]
