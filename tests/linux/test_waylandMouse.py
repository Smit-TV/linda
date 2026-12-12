"""Wayland mouse input uses only the authorized helper and refuses uncertain absolute positions."""

import harness
import pytest


@pytest.mark.rigSession("wayland")
def test_mouseEventsUseTheAuthorizedHelperAndPreserveWheelSteps(tmp_path):
	done = harness.runChild(
		tmp_path,
		"""
from linuxPlatform import NoLinuxImplementation, inputHook, pointer, waylandMouse
events = []
inputHook.canInjectMouse = lambda: True
inputHook.injectMouse = lambda kind, code, value: events.append((kind, code, value)) or True
waylandMouse.mouseEvent(
	pointer.MOUSEEVENTF_MOVE | pointer.MOUSEEVENTF_LEFTDOWN | pointer.MOUSEEVENTF_WHEEL,
	12, -4, 240,
)
try:
	waylandMouse.mouseEvent(pointer.MOUSEEVENTF_MOVE | pointer.MOUSEEVENTF_ABSOLUTE, 12, -4)
except NoLinuxImplementation:
	absolute = "refused"
result = {"events": events, "absolute": absolute}
""",
	)
	done.assertClean(ignoring={"noLinuxImplementation"})
	assert done.value == {
		"events": [[2, 0, 12], [2, 1, -4], [1, 0x110, 1], [2, 8, 2]],
		"absolute": "refused",
	}


@pytest.mark.rigSession("wayland")
def testMouseInputRefusesCleanlyWhenTheHelperCannotOpenUinput(tmp_path):
	done = harness.runChild(
		tmp_path,
		"""
from linuxPlatform import NoLinuxImplementation, inputHook, waylandMouse
inputHook.canInjectMouse = lambda: False
refused = not waylandMouse.canInject()
try:
	waylandMouse.mouseEvent(0x0002, 0, 0)
except NoLinuxImplementation as e:
	message = str(e)
result = {"refused": refused, "message": message}
""",
	)
	done.assertClean(ignoring={"noLinuxImplementation"})
	assert done.value == {
		"refused": True,
		"message": "this is a Wayland session",
	}
