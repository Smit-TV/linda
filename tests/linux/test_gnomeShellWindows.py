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
NO_ACCESS = "Not available in this Wayland session: Linda's GNOME Shell extension did not give Linda access."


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

		# As YouTube's Skip navigation, which is above the screen until it has the focus.
		Navigator.location = RectLTWH(16, -972, 128, 40)
		commands.script_moveMouseToNavigatorObject(None)
		result["offScreen"] = list(spoken)
		result["sentOffScreen"] = len(fake.sent)
		spoken.clear()


		def denied(method, *args, **kwargs):
			if method == "Get":
				return (4,)
			raise shellWindows.AccessDenied("not the program linda-keyd captures for")


		shellWindows.forget()
		shellWindows._call = denied
		shellWindows.obtainAccess = lambda: False
		commands.script_moveMouseToNavigatorObject(None)
		commands.script_moveNavigatorObjectToMouse(None)
		result["withoutAccess"] = list(spoken)
		result["sentWithoutAccess"] = len(fake.sent)
		""",
		GNOME_WAYLAND,
	)
	assert value["withoutExtension"] == [NO_EXTENSION, NO_EXTENSION]
	assert value["withoutHelper"] == [UNAVAILABLE]
	assert value["spoken"] == []
	assert value["sent"] == [value["expected"]]
	assert value["mouseObject"]
	# The pointer is not put at the edge of the screen for it, on something else.
	assert value["offScreen"] == ["Object has no location"]
	assert value["sentOffScreen"] == 1
	# The extension is there, and says no: neither that it is missing nor that the object has no place.
	assert [text for text in value["withoutAccess"] if text.startswith("Not")] == [NO_ACCESS, NO_ACCESS]
	assert value["sentWithoutAccess"] == 1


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
		handler.nodeAtPointAtRest = lambda window, x, y: "inWindow"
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
		GNOME_WAYLAND,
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
		GNOME_WAYLAND,
	)
	# The overview's unnamed background names nothing: the application is not said instead.
	assert value["overview"] is None
