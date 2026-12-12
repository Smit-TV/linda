# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2006-2026 NV Access Limited, Linda contributors
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Relative Wayland pointer input through linda-keyd's session-authorized uinput device."""

import threading

from linuxPlatform import NoLinuxImplementation

_buttonLock = threading.Lock()
_buttonsDown: set[int] = set()


def canInject() -> bool:
	"""Whether linda-keyd is serving this session and has made its virtual device available."""
	from linuxPlatform import inputHook

	return inputHook.canInjectMouse()


def _unavailable() -> NoLinuxImplementation:
	return NoLinuxImplementation("the mouse pointer", "this is a Wayland session")


def mouseEvent(flags: int, x: int, y: int, data: int = 0) -> None:
	"""Send relative pointer motion, buttons and wheel events through linda-keyd.

	Absolute movement is refused: Wayland AT-SPI coordinates and uinput absolute ranges do not
	provide a reliable mapping across compositors, output layouts and fractional scaling.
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


def moveTo(x: int, y: int) -> None:
	"""Refuse absolute movement when no compositor-independent screen mapping is available."""
	raise _unavailable()


def keyState(vkCode: int) -> int:
	"""Return the down state of a button Linda injected through linda-keyd."""
	if not canInject():
		close()
		return 0
	button = {0x01: 0x110, 0x02: 0x111, 0x04: 0x112, 0x05: 0x113, 0x06: 0x114}.get(vkCode)
	with _buttonLock:
		return 1 << 15 if button in _buttonsDown else 0


def close() -> None:
	"""Forget locally tracked buttons when Linda shuts down."""
	with _buttonLock:
		_buttonsDown.clear()
