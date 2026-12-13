"""The moves between the pointer and the navigator object in a GNOME Wayland session, through Linda's GNOME
Shell extension (gnome-shell-extension/): which window GNOME Shell has is an accessible's, where its space's
corner is on the screen, the window uppermost at a point, and the commands, which move the pointer through
linda-keyd to the place found and say why they cannot without the extension.

The rectangles are those GNOME Shell 51 gave, headless, for windows of GTK 3, GTK 4, Firefox and
Chromium, beside the extents their top-level accessibles gave in the space Linda asks for, and the check
box clicked at the place found (shellWindows' docstring). GNOME Shell itself is not in the rig: the
extension's answers are given here. Run under the rig:

	nix develop . -c bash -c 'meson devenv -C build --workdir "$PWD" tests/linux/rig python3 -m pytest -q tests/linux/test_gnomeShellWindows.py'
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
WAYLAND = {**UNSET, "LINDA_SESSION_TYPE": "wayland"}
UNAVAILABLE = "Not available in this Wayland session."
NO_EXTENSION = (
	"Not available in this Wayland session: Linda's GNOME Shell extension is not installed or not enabled."
)


def run(tmpPath: Path, code: str, env: dict[str, str | None]) -> dict:
	done = harness.runChild(tmpPath, PRELUDE + textwrap.dedent(code), env=env)
	done.assertClean()
	return done.value


PRELUDE = """
from linuxPlatform import shellWindows
from linuxPlatform.shellWindows import ShellWindow


def window(pid, title, frame, buffer, client=None, windowType=0, focused=False, visible=True, id=1):
	return ShellWindow(
		id=id, pid=pid, title=title, clientType="wayland", windowType=windowType, focused=focused,
		visible=visible, frame=frame, buffer=buffer, client=client or buffer,
	)


# What GNOME Shell 51 gave for each, and the top-level's own extents in Linda's space for it.
MEASURED = {
	"gtk3": (window(1, "Calib gtk3", (390, 310, 500, 437), (364, 287, 552, 489)), (0, 0, 552, 489)),
	"gtk4": (window(1, "Calib gtk4", (390, 328, 500, 400), (376, 316, 528, 429)), (0, 0, 500, 400)),
	"firefox": (window(1, "Calib web", (0, 32, 1280, 992), (0, 32, 1280, 992)), (0, 0, 1280, 992)),
	"chromium": (window(1, "Calib web", (131, 47, 1018, 962), (115, 37, 1050, 1004)), (10, 10, 1050, 1004)),
	# A program that draws its own title bar of 37 pixels and borders of 1 outside the content, which is
	# what its top-level is.
	"titleBar": (window(1, "Calib qt", (100, 100, 502, 438), (100, 100, 502, 438)), (0, 0, 500, 400)),
}


class Extension:
	\"\"\"The extension's answers on the session bus, which _call is made to give.\"\"\"

	def __init__(self, windows, pointer=(0, 0)):
		self.windows = windows
		self.pointer = pointer
		self.calls = []

	def __call__(self, method, replyType, args=None, interface=shellWindows.INTERFACE):
		self.calls.append(method)
		if method == "Get":
			return (1,)
		if method == "GetWindows":
			return ([
				{
					"id": w.id, "pid": w.pid, "title": w.title, "clientType": w.clientType,
					"windowType": w.windowType, "focused": w.focused, "visible": w.visible,
					"frame": w.frame, "buffer": w.buffer, "client": w.client,
				}
				for w in self.windows
			],)
		if method == "GetPointer":
			return self.pointer
		raise AssertionError(method)


def absent(method, replyType, args=None, interface=None):
	raise shellWindows.NotAvailable("The name is not activatable")
"""


@pytest.mark.rigSession("x11")
def test_eachToolkitsSpaceStartsWhereGnomeShellAndItsTopLevelSayAndTheWindowIsFoundByProcessAndTitle(
	tmp_path: Path,
):
	value = run(
		tmp_path,
		"""
		result = {name: list(shellWindows.spaceOrigin(w, top)) for name, (w, top) in MEASURED.items()}
		result["noTopLevel"] = list(shellWindows.spaceOrigin(MEASURED["gtk4"][0], None))
		main = window(7, "Editor", (0, 0, 800, 600), (0, 0, 800, 600), id=1)
		menu = window(7, "", (40, 40, 200, 300), (30, 30, 220, 320), windowType=10, id=2)
		other = window(7, "Preferences", (100, 100, 400, 300), (100, 100, 400, 300), focused=True, id=3)
		stranger = window(8, "Editor", (0, 0, 800, 600), (0, 0, 800, 600), id=4)
		stack = [main, menu, other, stranger]
		match = shellWindows.matchWindow
		result["byTitle"] = match(stack, 7, "Editor", None).id
		result["menuBySize"] = match(stack, 7, "", (220, 320)).id
		result["focusedOtherwise"] = match(stack, 7, "Gone", None).id
		result["noProcess"] = match(stack, 9, "Editor", None)
		# A Flatpak program's top-level comes through the sandbox's proxy, a process with no window.
		result["sandboxedByTitle"] = match(stack, 9, "Preferences", None).id
		result["sandboxedBySize"] = match(stack, 9, "Editor", (800, 600))
		result["sandboxedUntitled"] = match(stack, 9, "", (220, 320))
		# Two of its title and size, one focused and shown, the other hidden: the shown one, and with only
		# the hidden one, none.
		shown = window(7, "Files", (0, 0, 640, 480), (0, 0, 640, 480), focused=True, id=6)
		hiddenTwin = window(8, "Files", (0, 0, 640, 480), (0, 0, 640, 480), visible=False, id=7)
		result["sandboxedShown"] = match([shown, hiddenTwin], 9, "Files", (640, 480)).id
		result["sandboxedShownByTitle"] = match([hiddenTwin, shown], 9, "Files", None).id
		result["sandboxedOnlyHidden"] = match([hiddenTwin], 9, "Files", (640, 480))
		hidden = window(5, "Hidden", (0, 0, 1280, 1024), (0, 0, 1280, 1024), visible=False, id=5)
		result["uppermost"] = shellWindows.windowAt([main, other, hidden], 150, 150).id
		result["below"] = shellWindows.windowAt([main, other, hidden], 700, 500).id
		result["none"] = shellWindows.windowAt([main, other, hidden], 900, 900)
		""",
		WAYLAND,
	)
	# Each checked under GNOME Shell 51 by clicking a check box at the place found from it, but Chromium's,
	# which took no pointer there: its document starts at its frame's corner, as this has it.
	assert value["gtk3"] == [364, 287]
	assert value["gtk4"] == [390, 328]
	assert value["firefox"] == [0, 32]
	assert value["chromium"] == [105, 27]
	assert value["titleBar"] == [101, 137]
	assert value["noTopLevel"] == [390, 328]
	assert value["byTitle"] == 1
	assert value["menuBySize"] == 2
	assert value["focusedOtherwise"] == 3
	# Two windows of that title, of other processes: neither is taken for it.
	assert value["noProcess"] is None
	assert value["sandboxedByTitle"] == 3
	# Two shown of its title and size, of two processes: neither, rather than one that may be another
	# program's.
	assert value["sandboxedBySize"] is None
	assert value["sandboxedUntitled"] is None
	assert value["sandboxedShown"] == 6
	assert value["sandboxedShownByTitle"] == 6
	assert value["sandboxedOnlyHidden"] is None
	assert value["uppermost"] == 3
	assert value["below"] == 1
	assert value["none"] is None


@pytest.mark.rigSession("x11")
def test_aPointInAWindowGoesToTheScreenAndBackThroughTheExtension(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		from linuxPlatform.atspi import handler


		class Node:
			def __init__(self, name, busName=":1.5"):
				self.name = name
				self.busName = busName


		app, top, button = Node("app"), Node("Calib gtk3"), Node("button")


		class Client:
			def toolkit(self, node):
				return "clutter" if node.name == "top bar" else "gtk"

			def topLevel(self, node):
				return top

			def processID(self, node):
				return 1

			def name(self, node):
				return node.name

			def states(self, node):
				return frozenset({"active"})

			def extents(self, node):
				return MEASURED["gtk3"][1]

			def isHung(self, busName):
				return False

			def children(self, node):
				return [top]


		shellWindows._client = Client
		handler.applications = lambda: [app]
		gtk3 = MEASURED["gtk3"][0]
		shellWindows._call = Extension([gtk3])
		result = {"screen": list(shellWindows.screenPoint(button, 176 + 175, 239 + 11))}
		found = shellWindows.windowPoint(715, 537)
		result["window"] = [found[0].name, found[1], found[2]]
		result["outside"] = shellWindows.windowPoint(10, 10)
		# A popup menu over it, of the same program, which gives AT-SPI nothing for it, as Telegram's
		# context menu of a message under GNOME Shell 51.2: no top-level has its title or size.
		popup = window(1, "", (600, 500, 156, 248), (595, 496, 166, 258), windowType=9, id=2)
		shellWindows._call = Extension([gtk3, popup])
		result["popup"] = shellWindows.windowPoint(650, 550)
		result["besidePopup"] = shellWindows.windowPoint(850, 400)[0].name
		shellWindows._call = Extension([])
		try:
			shellWindows.screenPoint(button, 1, 1)
		except LookupError as e:
			result["noWindow"] = str(e)
		# GNOME Shell's own objects have no window of GNOME Shell's: the stage is the screen.
		result["shell"] = list(shellWindows.screenPoint(Node("top bar"), 900, 14))
		""",
		WAYLAND,
	)
	assert value["shell"] == [900, 14]
	assert value["popup"] is None
	assert value["besidePopup"] == "Calib gtk3"
	assert value["screen"] == [715, 537]
	assert value["window"] == ["Calib gtk3", 351, 250]
	assert value["outside"] is None
	assert value["noWindow"] == "GNOME Shell has no window of process 1"


@pytest.mark.rigSession("x11")
def test_aFlatpakProgramsWindowIsFoundThoughItsAccessibilityComesThroughTheSandboxsProxy(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		from linuxPlatform.atspi import handler


		class Node:
			def __init__(self, name, busName=":1.5"):
				self.name = name
				self.busName = busName


		proxy, top, button = Node("app"), Node("Calib gtk3"), Node("button")
		other, otherTop = Node("other", ":1.6"), Node("Calib gtk3", ":1.6")


		class Client:
			def toolkit(self, node):
				return "gtk"

			def topLevel(self, node):
				return top

			def processID(self, node):
				# The proxy's process, not the program's, which GNOME Shell gives; the other program's has a
				# window of its own, of another title.
				return 2 if node.busName == ":1.6" else 99

			def name(self, node):
				return node.name

			def states(self, node):
				return frozenset({"active"})

			def extents(self, node):
				return MEASURED["gtk3"][1]

			def isHung(self, busName):
				return False

			def children(self, node):
				return [otherTop] if node is other else [top]


		shellWindows._client = Client
		handler.applications = lambda: [other, proxy]
		gtk3 = MEASURED["gtk3"][0]
		elsewhere = window(2, "Somewhere else", (0, 0, 100, 100), (0, 0, 100, 100), id=9)
		shellWindows._call = Extension([elsewhere, gtk3])
		result = {"screen": list(shellWindows.screenPoint(button, 176 + 175, 239 + 11))}
		found = shellWindows.windowPoint(715, 537)
		result["window"] = [found[0].name, found[0].busName, found[1], found[2]]
		""",
		WAYLAND,
	)
	assert value["screen"] == [715, 537]
	assert value["window"] == ["Calib gtk3", ":1.5", 351, 250]


@pytest.mark.rigSession("x11")
def test_theMouseCommandsMoveThePointerThroughLindaKeydOnlyWithTheExtension(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		import languageHandler

		languageHandler.setLanguage("en")
		import NVDAHelper  # noqa: F401
		import api
		import globalCommands
		import ui
		from locationHelper import RectLTWH
		from linuxPlatform import inputHook, pointer


		class FakeSource:
			canPoint = True

			def __init__(self):
				self.sent = []

			def pointerMove(self, x, y):
				self.sent.append([x, y])

			def pointerButton(self, button, down):
				pass

			def isPointerButtonDown(self, button):
				return False


		class Node:
			busName = ":1.5"


		class Navigator:
			node = Node()
			location = RectLTWH(150, 217, 350, 26)
			isBelowLockScreen = False


		class Review:
			# A review position with no location of its own, so that the navigator object's is taken.

			obj = Navigator()

			def copy(self):
				return self

			def collapse(self):
				pass

			def expand(self, unit):
				pass

			@property
			def boundingRects(self):
				raise LookupError

			@property
			def pointAtStart(self):
				raise LookupError


		class Client:
			def toolkit(self, node):
				return "gtk"

			def topLevel(self, node):
				return node

			def processID(self, node):
				return 1

			def name(self, node):
				return "Calib gtk4"

			def extents(self, node):
				return MEASURED["gtk4"][1]


		spoken = []
		ui.message = spoken.append
		fake = FakeSource()
		navigator = Review.obj
		api.getReviewPosition = Review
		api.getNavigatorObject = lambda: navigator
		mouseObjects = []
		api.setMouseObject = mouseObjects.append
		pointer.desktopBounds = lambda: (0, 0, 1280, 1024)
		shellWindows._client = Client
		commands = globalCommands.commands
		result = {}

		shellWindows._call = absent
		commands.script_moveMouseToNavigatorObject(None)
		commands.script_moveNavigatorObjectToMouse(None)
		result["withoutExtension"] = list(spoken)
		spoken.clear()

		shellWindows.forget()
		shellWindows._call = Extension([MEASURED["gtk4"][0]])
		commands.script_moveMouseToNavigatorObject(None)
		result["withoutHelper"] = list(spoken)
		spoken.clear()

		inputHook.pointerSource = lambda: fake
		commands.script_moveMouseToNavigatorObject(None)
		result["spoken"] = list(spoken)
		result["sent"] = fake.sent
		result["expected"] = list(pointer.toHelperRange(390 + 150 + 175, 328 + 217 + 13, (0, 0, 1280, 1024)))
		result["mouseObject"] = mouseObjects == [navigator]
		""",
		GNOME_WAYLAND,
	)
	assert value["withoutExtension"] == [NO_EXTENSION, NO_EXTENSION]
	assert value["withoutHelper"] == [UNAVAILABLE]
	assert value["spoken"] == []
	assert value["sent"] == [value["expected"]]
	assert value["mouseObject"]


@pytest.mark.rigSession("x11")
def test_outsideGnomeTheMouseCommandsSayTheSessionLacksThem(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		import languageHandler

		languageHandler.setLanguage("en")
		import NVDAHelper  # noqa: F401
		import globalCommands
		import ui

		spoken = []
		ui.message = spoken.append
		asked = []
		shellWindows._call = lambda *args, **kwargs: asked.append(args)
		globalCommands.commands.script_moveMouseToNavigatorObject(None)
		globalCommands.commands.script_moveNavigatorObjectToMouse(None)
		result = {"spoken": spoken, "asked": len(asked)}
		""",
		WAYLAND,
	)
	assert value["spoken"] == [UNAVAILABLE, UNAVAILABLE]
	# GNOME Shell is not asked outside GNOME.
	assert value["asked"] == 0
