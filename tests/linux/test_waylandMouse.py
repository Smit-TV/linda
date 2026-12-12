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


@pytest.mark.rigSession("wayland")
def test_compositorLayoutsAndWindowsAreReadInLogicalCoordinates(tmp_path):
	done = harness.runChild(
		tmp_path,
		"""
from linuxPlatform import waylandWindows as w
tree = {"type": "root", "nodes": [{"type": "output", "nodes": [{"type": "workspace", "nodes": [
	{"type": "con", "pid": 7, "name": "Editor", "focused": False, "visible": True,
		"rect": {"x": 1920, "y": 0, "width": 960, "height": 1080},
		"window_rect": {"x": 2, "y": 30, "width": 956, "height": 1048}},
	{"type": "con", "nodes": [{"type": "con", "pid": 7, "name": "Other", "focused": True,
		"rect": {"x": 2880, "y": 0, "width": 960, "height": 1080},
		"window_rect": {"x": 0, "y": 0, "width": 960, "height": 1080}}]},
], "floating_nodes": [{"type": "floating_con", "pid": 9, "name": "Float", "focused": False,
	"rect": {"x": 100, "y": 200, "width": 300, "height": 200},
	"window_rect": {"x": 1, "y": 1, "width": 298, "height": 198}}]}]}]}
windows = w.swayWindows(tree)
outputs = [
	{"active": True, "rect": {"x": 0, "y": 0, "width": 1920, "height": 1080}},
	{"active": True, "rect": {"x": 1920, "y": 0, "width": 1920, "height": 1080}},
	{"active": False, "rect": {"x": 9999, "y": 0, "width": 10, "height": 10}},
]
monitors = [
	{"x": 0, "y": 0, "width": 3840, "height": 2160, "scale": 2.0, "transform": 0},
	{"x": 1920, "y": 0, "width": 1920, "height": 1080, "scale": 1.0, "transform": 1},
]
clients = [
	{"pid": 5, "title": "Term", "at": [10, 20], "size": [800, 600], "mapped": True, "focusHistoryID": 0},
	{"pid": 5, "title": "Gone", "at": [0, 0], "size": [1, 1], "mapped": False},
]
result = {
	"sway": [[x.pid, x.title, x.x, x.y, x.width, x.height, x.focused] for x in windows],
	"swayLayout": w.swayLayout(outputs),
	"hyprLayout": w.hyprlandLayout(monitors),
	"hypr": [[x.pid, x.title, x.x, x.y, x.focused] for x in w.hyprlandWindows(clients)],
	"byTitle": w.find(windows, 7, "Editor").title,
	"byFocus": w.find(windows, 7, "Untitled").title,
	"none": w.find(windows, 8, None),
}
""",
	)
	done.assertClean()
	assert done.value == {
		"sway": [
			[7, "Editor", 1922, 30, 956, 1048, False],
			[7, "Other", 2880, 0, 960, 1080, True],
			[9, "Float", 101, 201, 298, 198, False],
		],
		"swayLayout": [0, 0, 3840, 1080],
		"hyprLayout": [0, 0, 3000, 1920],
		"hypr": [[5, "Term", 10, 20, True]],
		"byTitle": "Editor",
		"byFocus": "Other",
		"none": None,
	}


@pytest.mark.rigSession("wayland")
def test_aWindowPointGoesOutAsAbsoluteAxesThatAlwaysMove(tmp_path):
	done = harness.runChild(
		tmp_path,
		"""
from linuxPlatform import NoLinuxImplementation, inputHook, waylandMouse, waylandWindows
events = []
inputHook.canInjectMouse = lambda: True
inputHook.injectMouse = lambda kind, code, value: events.append((kind, code, value)) or True
waylandWindows.isAvailable = lambda: True
waylandWindows.layout = lambda: (0, 0, 2048, 1024)
waylandWindows.windows = lambda: [
	waylandWindows.Window(4, "Frame", 1024, 512, 400, 300, False, True),
]
waylandMouse.moveToWindowPoint(4, "Frame", 0, 0)
first = list(events)
events.clear()
# The kernel drops a value an axis already has, so the same place again first steps off it.
waylandMouse.moveToWindowPoint(4, "Frame", 0, 0)
again = list(events)
corners = [
	waylandMouse.absolutePosition(0, 0, (0, 0, 2048, 1024)),
	waylandMouse.absolutePosition(2047, 1023, (0, 0, 2048, 1024)),
	waylandMouse.absolutePosition(-50, 5000, (0, 0, 2048, 1024)),
	waylandMouse.absolutePosition(100, 100, (-100, -100, 400, 400)),
]
try:
	waylandMouse.moveToWindowPoint(99, None, 0, 0)
except NoLinuxImplementation:
	missing = "refused"
waylandWindows.isAvailable = lambda: False
canMove = waylandMouse.canMoveTo()
result = {"first": first, "again": again, "corners": corners, "missing": missing, "canMove": canMove}
""",
	)
	done.assertClean(ignoring={"noLinuxImplementation"})
	assert done.value == {
		"first": [[3, 0, 32784], [3, 1, 32800]],
		"again": [[3, 0, 32783], [3, 0, 32784], [3, 1, 32799], [3, 1, 32800]],
		"corners": [[16, 32], [65520, 65504], [0, 65535], [32849, 32849]],
		"missing": "refused",
		"canMove": False,
	}


@pytest.mark.rigSession("sway")
def test_swayTellsItsLayoutAndWindowsOverItsSocket(tmp_path):
	done = harness.runChild(
		tmp_path,
		"""
from linuxPlatform import waylandWindows
result = {
	"compositor": waylandWindows.compositor(),
	"layout": waylandWindows.layout(),
	"windows": isinstance(waylandWindows.windows(), list),
}
""",
	)
	done.assertClean()
	assert done.value["compositor"] == "sway"
	_left, _top, width, height = done.value["layout"]
	assert width > 0 and height > 0
	assert done.value["windows"] is True


@pytest.mark.rigSession("wayland")
def test_hyprlandIsAskedOverItsRequestSocket(tmp_path):
	done = harness.runChild(
		tmp_path,
		"""
import json, os, socket, tempfile, threading
from linuxPlatform import waylandWindows
# A socket's path has to be short, as the test's own directory may not be.
runtime = tempfile.mkdtemp()
os.makedirs(os.path.join(runtime, "hypr", "sig"))
server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
server.bind(os.path.join(runtime, "hypr", "sig", ".socket.sock"))
server.listen(4)
asked = []

def serve():
	for _ in range(2):
		connection, _address = server.accept()
		with connection:
			command = connection.recv(64).decode()
			asked.append(command)
			answer = (
				[{"x": 0, "y": 0, "width": 1280, "height": 720, "scale": 1.0, "transform": 0}]
				if command == "j/monitors"
				else [{"pid": 3, "title": "T", "at": [5, 6], "size": [7, 8], "focusHistoryID": 0}]
			)
			connection.sendall(json.dumps(answer).encode())

thread = threading.Thread(target=serve)
thread.start()
os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "sig"
os.environ["XDG_RUNTIME_DIR"] = runtime
waylandWindows.compositor = lambda: "hyprland"
layout = waylandWindows.layout()
windows = [[w.pid, w.x, w.y] for w in waylandWindows.windows()]
thread.join(5)
result = {"layout": layout, "windows": windows, "asked": asked}
""",
	)
	done.assertClean()
	assert done.value == {
		"layout": [0, 0, 1280, 720],
		"windows": [[3, 5, 6]],
		"asked": ["j/monitors", "j/clients"],
	}


MOVE_TO_FOCUS = """
import languageHandler

languageHandler.setLanguage("en")
import NVDAHelper  # noqa: F401
import api
import globalCommands
import mouseHandler
import ui
from linuxPlatform import pointer
from locationHelper import RectLTWH


class Focus:
	location = RectLTWH(100, 50, 40, 20)
	isBelowLockScreen = False

	def makeTextInfo(self, position):
		raise NotImplementedError


focus = Focus()
moves, spoken, mouseObjects = [], [], []
api.getFocusObject = lambda: focus
api.setMouseObject = lambda obj: mouseObjects.append(obj is focus) or True
mouseHandler.executeMouseMoveEvent = lambda x, y: mouseObjects.append((x, y))
pointer.canMoveToObjects = lambda: True
pointer.moveToObjectPoint = lambda obj, x, y: moves.append((obj is focus, x, y))
ui.message = spoken.append
globalCommands.commands.script_moveMouseToFocus(None)
pointer.canMoveToObjects = lambda: False
globalCommands.commands.script_moveMouseToFocus(None)
result = {"moves": moves, "spoken": spoken, "mouseObjects": mouseObjects}
"""


@pytest.mark.rigSession("x11", "wayland")
def test_moveMouseToFocusPlacesThePointerAtTheFocusCentre(tmp_path):
	done = harness.runChild(tmp_path, MOVE_TO_FOCUS)
	done.assertClean()
	wayland = harness.rigSession() != "x11"
	assert done.value == {
		"moves": [[True, 120, 60]],
		"spoken": ["Not available in this Wayland session."],
		# A Wayland layout has no objects at its points, so the focus itself becomes the mouse's object.
		"mouseObjects": [True] if wayland else [[120, 60]],
	}


@pytest.mark.rigSession("wayland")
def test_aWindowsOriginIsWhereItsToolkitMeasuresFrom(tmp_path):
	done = harness.runChild(
		tmp_path,
		"""
from linuxPlatform import waylandWindows as w
answer = '[{"pid": 4, "title": "Edit", "focused": true, "visible": true,'
answer += ' "frame": [100, 50, 800, 600], "buffer": [76, 26, 848, 648]}]'
window, = w.gnomeWindows(answer)
result = {
	"parsed": [window.pid, window.title, window.x, window.y, window.width, window.height, list(window.buffer)],
	# GTK 3 measures from its whole surface, shadows and all.
	"gtk3": window.origin((0, 0, 848, 648)),
	# GTK 4 from its frame.
	"gtk4": window.origin((0, 0, 800, 600)),
	# Qt from inside the title bar and borders it draws itself.
	"qt": window.origin((0, 0, 790, 560)),
	"unknown": window.origin(None),
	"sway": w.Window(1, "", 10, 20, 300, 200, True, True).origin((0, 0, 300, 200)),
}
""",
	)
	done.assertClean()
	assert done.value == {
		"parsed": [4, "Edit", 100, 50, 800, 600, [76, 26, 848, 648]],
		"gtk3": [76, 26],
		"gtk4": [100, 50],
		"qt": [105, 85],
		"unknown": [100, 50],
		"sway": [10, 20],
	}


@pytest.mark.rigSession("wayland")
def test_theGnomeExtensionIsTurnedOnOrInstalledForTheUser(tmp_path):
	done = harness.runChild(
		tmp_path,
		f"""
import json, os
from linuxPlatform import gnomeExtension as g
os.environ["XDG_DATA_HOME"] = {str(tmp_path / "data")!r}
calls = []
g.answers = lambda: bool(calls and calls[-1] == "EnableExtension")
g._call = lambda method, *arguments: calls.append(method)
g.info = lambda: {{"state": 2.0}}
g.ENABLE_WAIT = 0.5
turnedOn = g.ensure().value
g.answers = lambda: False
g.info = lambda: {{}}
installed = g.ensure().value
copy = g.userDirectory()
metadata = json.loads((copy / "metadata.json").read_text())
g.source = lambda: None
missing = g.ensure().value
result = {{
	"turnedOn": turnedOn,
	"calls": calls,
	"installed": installed,
	"uuid": metadata["uuid"],
	"script": (copy / "extension.js").is_file(),
	"missing": missing,
}}
""",
	)
	done.assertClean()
	assert done.value == {
		"turnedOn": "ready",
		"calls": ["EnableExtension"],
		"installed": "installed",
		"uuid": "linda@mudb0y.github.io",
		"script": True,
		"missing": "missing",
	}
