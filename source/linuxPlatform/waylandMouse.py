# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2006-2026 NV Access Limited, Linda contributors
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Wayland pointer input through linda-keyd's session-authorized uinput device.

Buttons, wheels and relative motion go out as they come. An absolute position goes out on the device's
ABS_X and ABS_Y, which the compositor maps onto the box around all its outputs; it is worked out from
the layout the compositor tells of (see waylandWindows), so only where one does.
"""

import threading

from linuxPlatform import NoLinuxImplementation

_buttonLock = threading.Lock()
_buttonsDown: set[int] = set()
EV_ABS, ABS_X, ABS_Y = 3, 0, 1
#: The largest value of the absolute axes, keydClient.POINTER_ABS_MAX.
POINTER_ABS_MAX = 65535
_absLock = threading.Lock()
#: The value last sent on each absolute axis. The kernel drops an absolute event that repeats its
#: axis's value, which would leave the pointer where the person has moved it since.
_lastAbs: dict[int, int] = {}


def canInject() -> bool:
	"""Whether linda-keyd is serving this session and has made its virtual device available."""
	from linuxPlatform import inputHook

	return inputHook.canInjectMouse()


def _unavailable() -> NoLinuxImplementation:
	return NoLinuxImplementation("the mouse pointer", "this is a Wayland session")


def mouseEvent(flags: int, x: int, y: int, data: int = 0) -> None:
	"""Send relative pointer motion, buttons and wheel events through linda-keyd.

	MOUSEEVENTF_ABSOLUTE is refused: its range is the primary screen's on Windows, which has no
	counterpart in a Wayland layout; moveTo places the pointer in layout coordinates instead.
	"""
	from linuxPlatform import inputHook
	from linuxPlatform.pointer import (
		MOUSEEVENTF_ABSOLUTE,
		MOUSEEVENTF_HWHEEL,
		MOUSEEVENTF_LEFTDOWN,
		MOUSEEVENTF_LEFTUP,
		MOUSEEVENTF_MIDDLEDOWN,
		MOUSEEVENTF_MIDDLEUP,
		MOUSEEVENTF_MOVE,
		MOUSEEVENTF_RIGHTDOWN,
		MOUSEEVENTF_RIGHTUP,
		MOUSEEVENTF_WHEEL,
		MOUSEEVENTF_XDOWN,
		MOUSEEVENTF_XUP,
	)

	EV_KEY, EV_REL = 1, 2

	if not canInject():
		raise _unavailable()
	if flags & MOUSEEVENTF_MOVE and flags & MOUSEEVENTF_ABSOLUTE:
		raise _unavailable()
	events: list[tuple[int, int, int]] = []
	if flags & MOUSEEVENTF_MOVE and (x or y):
		events.extend(((EV_REL, 0, max(-32767, min(32767, x))), (EV_REL, 1, max(-32767, min(32767, y)))))
	buttons = (
		(MOUSEEVENTF_LEFTDOWN, 0x110, 1),
		(MOUSEEVENTF_LEFTUP, 0x110, 0),
		(MOUSEEVENTF_RIGHTDOWN, 0x111, 1),
		(MOUSEEVENTF_RIGHTUP, 0x111, 0),
		(MOUSEEVENTF_MIDDLEDOWN, 0x112, 1),
		(MOUSEEVENTF_MIDDLEUP, 0x112, 0),
	)
	for flag, button, value in buttons:
		if flags & flag:
			events.append((EV_KEY, button, value))
	if flags & (MOUSEEVENTF_XDOWN | MOUSEEVENTF_XUP):
		if data not in (1, 2):
			raise ValueError("unsupported extra mouse button")
		button = 0x113 if data == 1 else 0x114
		events.append((EV_KEY, button, int(bool(flags & MOUSEEVENTF_XDOWN))))
	if flags & (MOUSEEVENTF_WHEEL | MOUSEEVENTF_HWHEEL) and data:
		code = 8 if flags & MOUSEEVENTF_WHEEL else 6
		events.append((EV_REL, code, int(data / 120) or (1 if data > 0 else -1)))
	for kind, code, value in events:
		if not inputHook.injectMouse(kind, code, value):
			raise _unavailable()
		if kind == EV_KEY:
			with _buttonLock:
				if value:
					_buttonsDown.add(code)
				else:
					_buttonsDown.discard(code)


def canMoveTo() -> bool:
	"""Whether the pointer can be placed at a position: linda-keyd serves the session, and the
	compositor tells where its outputs and windows are."""
	from linuxPlatform import waylandWindows

	return canInject() and waylandWindows.isAvailable()


def absolutePosition(x: int, y: int, layout: tuple[int, int, int, int]) -> tuple[int, int]:
	"""The values of ABS_X and ABS_Y that put the pointer at (x, y) in the compositor's layout, which
	maps the axes' range of POINTER_ABS_MAX + 1 steps onto layout, its left, top, width and height,
	as libinput's absolute pointer motion does."""
	left, top, width, height = layout
	steps = POINTER_ABS_MAX + 1
	absX = ((x - left) * steps + steps // 2) // max(1, width)
	absY = ((y - top) * steps + steps // 2) // max(1, height)
	return max(0, min(POINTER_ABS_MAX, absX)), max(0, min(POINTER_ABS_MAX, absY))


def _sendAbsolute(absX: int, absY: int) -> None:
	from linuxPlatform import inputHook

	with _absLock:
		for code, value in ((ABS_X, absX), (ABS_Y, absY)):
			events = [value]
			if _lastAbs.get(code) == value:
				events.insert(0, value - 1 if value else value + 1)
			for sent in events:
				if not inputHook.injectMouse(EV_ABS, code, sent):
					_lastAbs.clear()
					raise _unavailable()
				_lastAbs[code] = sent


def moveTo(x: int, y: int) -> None:
	"""Place the pointer at (x, y) in the compositor's layout coordinates."""
	from linuxPlatform import waylandWindows

	if not canMoveTo():
		raise _unavailable()
	layout = waylandWindows.layout()
	if layout is None:
		raise _unavailable()
	_sendAbsolute(*absolutePosition(x, y, layout))


def moveToWindowPoint(
	pid: int,
	title: str | None,
	x: int,
	y: int,
	own: tuple[int, int, int, int] | None = None,
) -> None:
	"""Place the pointer at (x, y) measured from the corner of process pid's window named title, as
	AT-SPI measures every position in a Wayland session; own is that window's accessible's extents in
	its own space, which tell where on the window its toolkit measures from (see Window.origin)."""
	from linuxPlatform import waylandWindows

	if not canMoveTo():
		raise _unavailable()
	window = waylandWindows.find(waylandWindows.windows(), pid, title)
	layout = waylandWindows.layout()
	if window is None or layout is None:
		raise NoLinuxImplementation("the mouse pointer", "the compositor does not tell where the window is")
	originX, originY = window.origin(own)
	_sendAbsolute(*absolutePosition(originX + x, originY + y, layout))


def keyState(vkCode: int) -> int:
	"""Return the down state of a button Linda injected through linda-keyd."""
	if not canInject():
		close()
		return 0
	button = {0x01: 0x110, 0x02: 0x111, 0x04: 0x112, 0x05: 0x113, 0x06: 0x114}.get(vkCode)
	with _buttonLock:
		return 1 << 15 if button in _buttonsDown else 0


def close() -> None:
	"""Forget locally tracked buttons and positions when Linda shuts down."""
	with _buttonLock:
		_buttonsDown.clear()
	with _absLock:
		_lastAbs.clear()
