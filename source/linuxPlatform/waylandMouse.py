# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2006-2026 NV Access Limited, Linda contributors
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Inject mouse events through a virtual evdev device in a Wayland session."""

from __future__ import annotations

import os
import threading
from typing import Any

_lock = threading.Lock()
_device: Any | None = None
_relativeDevice: Any | None = None
_buttonsDown: set[int] = set()


def _getDevice() -> Any:
	global _device
	if _device is None:
		from evdev import AbsInfo, UInput, ecodes

		capabilities = {
			ecodes.EV_ABS: [
				(ecodes.ABS_X, AbsInfo(value=0, min=0, max=65535, fuzz=0, flat=0, resolution=0)),
				(ecodes.ABS_Y, AbsInfo(value=0, min=0, max=65535, fuzz=0, flat=0, resolution=0)),
			],
			ecodes.EV_REL: [ecodes.REL_WHEEL, ecodes.REL_HWHEEL],
			ecodes.EV_KEY: [
				ecodes.BTN_LEFT,
				ecodes.BTN_RIGHT,
				ecodes.BTN_MIDDLE,
				ecodes.BTN_SIDE,
				ecodes.BTN_EXTRA,
			],
		}
		_device = UInput(capabilities, name="Linda Virtual Mouse")
	return _device


def _getRelativeDevice() -> Any:
	global _relativeDevice
	if _relativeDevice is None:
		from evdev import UInput, ecodes

		_relativeDevice = UInput(
			{
				ecodes.EV_REL: [
					ecodes.REL_X,
					ecodes.REL_Y,
					ecodes.REL_WHEEL,
					ecodes.REL_HWHEEL,
				],
				ecodes.EV_KEY: [
					ecodes.BTN_LEFT,
					ecodes.BTN_RIGHT,
					ecodes.BTN_MIDDLE,
					ecodes.BTN_SIDE,
					ecodes.BTN_EXTRA,
				],
			},
			name="Linda Virtual Mouse Motion",
		)
	return _relativeDevice


def canInject() -> bool:
	"""Whether a mouse device can be used in this Wayland session."""
	from linuxPlatform import displayServer

	return displayServer.isWayland() and os.access("/dev/uinput", os.W_OK)


def mouseEvent(flags: int, x: int, y: int, data: int = 0) -> None:
	"""Send mouse events through the virtual device, using Windows mouse event flags."""
	from evdev import ecodes

	with _lock:
		device = None
		relativeDevice = None
		if flags & 0x0001:
			if flags & 0x8000:
				device = _getDevice()
				x = max(0, min(65535, x * 65535 // 65536))
				y = max(0, min(65535, y * 65535 // 65536))
				device.write(ecodes.EV_ABS, ecodes.ABS_X, x)
				device.write(ecodes.EV_ABS, ecodes.ABS_Y, y)
			else:
				relativeDevice = _getRelativeDevice()
				relativeDevice.write(ecodes.EV_REL, ecodes.REL_X, x)
				relativeDevice.write(ecodes.EV_REL, ecodes.REL_Y, y)
				relativeDevice.syn()
		if flags & 0x0002:
			relativeDevice = relativeDevice or _getRelativeDevice()
			_setButton(relativeDevice, ecodes.BTN_LEFT, True)
		if flags & 0x0004:
			relativeDevice = relativeDevice or _getRelativeDevice()
			_setButton(relativeDevice, ecodes.BTN_LEFT, False)
		if flags & 0x0008:
			relativeDevice = relativeDevice or _getRelativeDevice()
			_setButton(relativeDevice, ecodes.BTN_RIGHT, True)
		if flags & 0x0010:
			relativeDevice = relativeDevice or _getRelativeDevice()
			_setButton(relativeDevice, ecodes.BTN_RIGHT, False)
		if flags & 0x0020:
			relativeDevice = relativeDevice or _getRelativeDevice()
			_setButton(relativeDevice, ecodes.BTN_MIDDLE, True)
		if flags & 0x0040:
			relativeDevice = relativeDevice or _getRelativeDevice()
			_setButton(relativeDevice, ecodes.BTN_MIDDLE, False)
		if flags & 0x0080:
			relativeDevice = relativeDevice or _getRelativeDevice()
			_setButton(relativeDevice, ecodes.BTN_SIDE if data == 1 else ecodes.BTN_EXTRA, True)
		if flags & 0x0100:
			relativeDevice = relativeDevice or _getRelativeDevice()
			_setButton(relativeDevice, ecodes.BTN_SIDE if data == 1 else ecodes.BTN_EXTRA, False)
		if flags & 0x0800 and data:
			relativeDevice = relativeDevice or _getRelativeDevice()
			relativeDevice.write(ecodes.EV_REL, ecodes.REL_WHEEL, 1 if data > 0 else -1)
		if flags & 0x1000 and data:
			relativeDevice = relativeDevice or _getRelativeDevice()
			relativeDevice.write(ecodes.EV_REL, ecodes.REL_HWHEEL, 1 if data > 0 else -1)
		if device is not None:
			device.syn()
		if relativeDevice is not None:
			relativeDevice.syn()


def _setButton(device: Any, button: int, down: bool) -> None:
	from evdev import ecodes

	device.write(ecodes.EV_KEY, button, int(down))
	if down:
		_buttonsDown.add(button)
	else:
		_buttonsDown.discard(button)


def moveTo(x: int, y: int) -> None:
	"""Move the pointer to a position in Linda's screen coordinates."""
	import wx

	displays = [wx.Display(i).GetGeometry() for i in range(wx.Display.GetCount())]
	left = min(display.x for display in displays)
	top = min(display.y for display in displays)
	width = max(display.x + display.width for display in displays) - left
	height = max(display.y + display.height for display in displays) - top
	absX = (x - left) * 65535 // max(1, width - 1)
	absY = (y - top) * 65535 // max(1, height - 1)
	from evdev import ecodes

	with _lock:
		device = _getDevice()
		device.write(ecodes.EV_ABS, ecodes.ABS_X, max(0, min(65535, absX)))
		device.write(ecodes.EV_ABS, ecodes.ABS_Y, max(0, min(65535, absY)))
		device.syn()


def keyState(vkCode: int) -> int:
	"""Return the down state of a mouse button sent by Linda."""
	from evdev import ecodes

	buttons = {0x01: ecodes.BTN_LEFT, 0x02: ecodes.BTN_RIGHT, 0x04: ecodes.BTN_MIDDLE}
	with _lock:
		return 1 << 15 if _buttonsDown.intersection({buttons.get(vkCode, -1)}) else 0


def close() -> None:
	"""Close the virtual device during Linda shutdown."""
	global _device, _relativeDevice
	with _lock:
		if _device is not None:
			_device.close()
			_device = None
		if _relativeDevice is not None:
			_relativeDevice.close()
			_relativeDevice = None
		_buttonsDown.clear()
