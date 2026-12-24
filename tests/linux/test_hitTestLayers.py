"""The object at a point in a window whose toolkit answers with the first child holding the point rather
than the uppermost: Telegram's Qt gave a message of the chat beneath its dialog for the point of the
dialog's Cancel button, the chat and the layer the dialog is in being siblings of one size, so the mouse
moved to Cancel read the chat. The tree is the one Telegram gave under GNOME Shell 51, in its window's
space. Run under the rig:

	nix develop . -c bash -c 'meson devenv -C build --workdir "$PWD" tests/linux/rig python3 -m pytest -q tests/linux/test_hitTestLayers.py'
"""

from pathlib import Path

import harness
import pytest

CODE = """
from linuxPlatform.atspi import client as atspiClient
from linuxPlatform.atspi import handler


class Node:
	def __init__(self, name, rect, children=(), shown=True, role="filler"):
		self.name = name
		self.role = role
		self.rect = rect
		self.children = list(children)
		self.shown = shown
		self.parent = None
		for child in self.children:
			child.parent = self

	def __repr__(self):
		return self.name


# Each cell of a message has the whole message's extents.
cells = [Node("Time", (686, -370, 1234, 1487)), Node("Link description", (686, -370, 1234, 1487))]
message = Node("chat message", (686, -370, 1234, 1487), cells, role="list item")
attach = Node("Add attachment", (688, 1125, 44, 46))
# The message field holds a bare viewport of its own size.
field = Node("Write a message...", (732, 1134, 1098, 28), [Node("", (732, 1134, 1098, 28))], role="text")
messageBar = Node("", (686, 1125, 1234, 46), [attach, field])
# A bare cover over the message bar, listed after it.
cover = Node("", (686, 1125, 1234, 46))
chat = Node("chat", (0, 60, 1920, 1111), [message, messageBar, cover])
label = Node("Are you sure?", (24, 14, 272, 88))
# Qt measures the dialog from its own corner: no point of the window is in it.
dialog = Node("dialog", (0, 0, 320, 118), [label])
cancel = Node("Cancel", (968, 661, 75, 34))
stop = Node("Stop", (1049, 661, 61, 34))
box = Node("box", (800, 525, 320, 180), [dialog, stop, cancel])
hidden = Node("hidden layer", (0, 60, 1920, 1111), [Node("hidden button", (968, 661, 75, 34))], shown=False)
layer = Node("layer", (0, 60, 1920, 1111), [Node("", (0, 60, 1920, 1111)), box])
top = Node("Telegram", (0, 0, 1920, 1171), [chat, layer, hidden])


class Client:
	toolkitName = "Qt"

	def toolkit(self, node):
		return self.toolkitName

	def children(self, node):
		return node.children

	def parent(self, node):
		return node.parent

	def role(self, node):
		return node.role

	def childCount(self, node):
		return len(node.children)

	def name(self, node):
		return node.name

	def extents(self, node):
		return node.rect

	def states(self, node):
		return frozenset({"visible", "showing"} if node.shown else {"visible"})

	def accessibleAtPoint(self, node, x, y):
		# Qt's own answer: the first child holding the point, the dialog's label from the box, and a
		# message itself, not one of its cells.
		if node is box and (x, y) == (900, 590):
			return label
		if node is message:
			return None
		for child in node.children:
			left, top_, width, height = child.rect
			if left <= x < left + width and top_ <= y < top_ + height:
				return child
		return None


client = Client()
handler.client = lambda: client
result = {
	"cancel": repr(handler._hitTest([top], None, 1005, 678)),
	"dialogText": repr(handler._hitTest([top], None, 900, 590)),
	"chat": repr(handler._hitTest([top], None, 300, 300)),
}
layer.shown = False
# With the dialog closed, the chat's message, not the last of its cells.
result["message"] = repr(handler._hitTest([top], None, 1300, 600))
# The bare cover over the message bar gives way to the button under it.
result["attach"] = repr(handler._hitTest([top], None, 700, 1140))
result["field"] = repr(handler._hitTest([top], None, 1200, 1148))
layer.shown = True
client.toolkitName = "gtk"
result["otherToolkit"] = repr(handler._hitTest([top], None, 1005, 678))

# GNOME Terminal's notebook as GTK 3 gave it: each page tab has its tab's extents alone, and holds its
# page, shown for the current tab only, elsewhere.
terminal = Node("Terminal", (0, 37, 1903, 1163), role="terminal")
pages = [
	Node("", (0, 37, 1920, 1163), [Node("Terminal", (0, 37, 1903, 1163), role="terminal")], shown=False),
	Node("", (0, 37, 1920, 1163), [terminal]),
]
tabs = [Node("tab 1", (181, 7, 271, 20), [pages[0]]), Node("tab 2", (835, 7, 228, 20), [pages[1]])]
notebook = Node("notebook", (0, 0, 1920, 1200), tabs, role="page tab list")
gnomeTerminal = Node("GNOME Terminal", (0, 0, 1920, 1200), [Node("", (0, 0, 1920, 1200), [notebook])])
found = handler._hitTest([gnomeTerminal], None, 300, 100)
result["terminal"] = [repr(found), found is terminal]
result["tab"] = repr(handler._hitTest([gnomeTerminal], None, 200, 10))

# GTK 4's Files showing icons, as it answered under GNOME Shell 51: its window gives, for the point of an
# icon, an accessible already gone, of no parent, whose role libatspi says is INVALID.
gone = Node("", (514, 253, 15, 32), role=None)
cell = Node(".python-version. File", (446, 203, 144, 133), role="table cell")
content = Node("Content View", (280, 46, 1640, 1125), [cell], role="table")
files = Node("ocrdesktop", (0, 0, 1920, 1171), [Node("", (0, 0, 1920, 1171), [Node("", (280, 46, 1640, 1125), [content])])])


class Gtk4Client(Client):
	toolkitName = "GTK"

	def role(self, node):
		if node.role is None:
			raise atspiClient.NodeGone("/gone")
		return node.role

	def accessibleAtPoint(self, node, x, y):
		if node is files:
			return gone
		if node is gone:
			return None
		return super().accessibleAtPoint(node, x, y)


client = Gtk4Client()
result["filesIcon"] = repr(handler._hitTest([files], None, 518, 270))

# Or, in another folder, with an unnamed panel of no children covering the whole view, whatever node it
# is asked from.
cover = Node("", (280, 46, 1640, 1125), role="panel")
folder = Node("tiny-voca. Folder", (446, 46, 144, 133), role="table cell")
view = Node("Content View", (280, 46, 1640, 1125), [folder], role="table")
scroll = Node("", (280, 46, 1640, 1125), [view], role="scroll pane")
overlay = Node("", (280, 46, 1640, 1125), [Node("", (280, 46, 1640, 1125), [scroll], role="panel"), cover])
window = Node("tinyVocaForScreenReading", (0, 0, 1920, 1171), [Node("", (0, 0, 1920, 1171), [overlay])])


class CoveredClient(Gtk4Client):
	def accessibleAtPoint(self, node, x, y):
		return cover


client = CoveredClient()
result["coveredFolder"] = repr(handler._hitTest([window], None, 518, 112))

# Its header bar: asked from the bar, it gives the path bar beside the search button for the button's
# point, which the path bar does not hold, and the button is a child of the bar, not a grandchild.
search = Node("Search Current Folder", (1468, 0, 34, 34), role="toggle button")
pathBar = Node("", (781, 3, 623, 28), [Node("tiny-voca", (781, 3, 100, 28), role="push button")], role="panel")
bar = Node("", (685, 0, 817, 34), [pathBar, search], role="panel")
header = Node("Files", (0, 0, 1920, 1171), [Node("", (279, 0, 1642, 40), [bar], role="tool bar")])


class PathBarClient(Gtk4Client):
	def accessibleAtPoint(self, node, x, y):
		if node is bar:
			return pathBar
		return None


client = PathBarClient()
result["searchButton"] = repr(handler._hitTest([header], None, 1485, 17))

# Its folder's button holds an unnamed box with the label alone in it, which is narrower than the button:
# for a point of the button beside the label, the box.
folderLabel = Node("tinyVocaForScreenReading", (781, 3, 178, 28), role="label")
labelBox = Node("", (781, 3, 623, 28), [folderLabel], role="panel")
folderButton = Node("tinyVocaForScreenReading", (781, 3, 643, 28), [labelBox], role="push button")
folderBar = Node("Files", (0, 0, 1920, 1171), [Node("", (279, 0, 1642, 40), [folderButton], role="tool bar")])


class LabelBoxClient(Gtk4Client):
	def accessibleAtPoint(self, node, x, y):
		return labelBox if node is folderBar else None


client = LabelBoxClient()
result["folderButton"] = repr(handler._hitTest([folderBar], None, 1100, 17))

# The context menu of a file, which Files keeps once it has closed: the window gives its items for the points
# they covered. They still say they are showing, and where they were; the menu alone has lost its size, and
# its parent no longer lists it.
script = Node("compile_strings.sh. File", (285, 46, 144, 133), role="table cell")
grid = Node("Content View", (280, 46, 1640, 1125), [script], role="table")
menuItem = Node("Cut", (303, 112, 250, 32), role="menu item")
contextMenu = Node("", (300, 60, 268, 430), [Node("", (303, 67, 262, 416), [menuItem], role="panel")], role="menu")
filesPanel = Node("", (280, 46, 1640, 1125), [grid, contextMenu], role="panel")
filesWindow = Node("Scripts", (0, 0, 1920, 1171), [filesPanel])


class ContextMenuClient(Gtk4Client):
	def accessibleAtPoint(self, node, x, y):
		return menuItem if node in (filesWindow, filesPanel, grid) else None


client = ContextMenuClient()
result["openMenu"] = repr(handler._hitTest([filesWindow], None, 357, 112))
contextMenu.rect = None
filesPanel.children.remove(contextMenu)
result["closedMenu"] = repr(handler._hitTest([filesWindow], None, 357, 112))

# Desktop Icons NG: each icon is an unnamed box, whose picture and caption are named nothing or partly, and
# the line with the focus and the whole name has no height.
def desktopIcon(name, y):
	picture = Node("", (24, y, 72, 72), role="image")
	caption = [Node(" \\n ", (2, y + 72, 116, 37), role="label"), Node(name, (41, y + 72, 38, 19), role="label")]
	line = Node(name + " Application", (2, y + 109, 116, 0), role="label")
	line.focusable = True
	return Node("", (2, y, 124, 117), [picture, Node("", (2, y + 72, 116, 37), caption, role="panel"), line], role="panel")


background = Node("", (0, 0, 1920, 1171), role="panel")
desktop = Node("", (0, 0, 1920, 1172), [background, desktopIcon("Chromium", 236), desktopIcon("ChatGPT", 938)], role="panel")
desktopWindow = Node("Desktop Icons 1", (0, 0, 1920, 1172), [desktop], role="frame")


class DesktopClient(Gtk4Client):
	def accessibleAtPoint(self, node, x, y):
		# The deepest at once, the uppermost first.
		while True:
			for child in reversed(node.children):
				left, top_, width, height = child.rect
				if left <= x < left + width and top_ <= y < top_ + height:
					node = child
					break
			else:
				return node

	def states(self, node):
		return super().states(node) | ({"focusable"} if getattr(node, "focusable", False) else set())


client = DesktopClient()
result["iconLine"] = repr(handler._hitTest([desktopWindow], None, 60, 1047))
result["iconPicture"] = repr(handler._hitTest([desktopWindow], None, 60, 270))
result["iconCaption"] = repr(handler._hitTest([desktopWindow], None, 60, 320))
result["noIcon"] = repr(handler._hitTest([desktopWindow], None, 900, 600))

# NVDA's own wx tree under GTK 3: its window is an unnamed panel with no children, which the tree's
# items are found in, and which is kept.
wxTree = Node("", (10, 40, 300, 400), role="panel")
lindaWindow = Node("Linda", (0, 0, 320, 480), [Node("", (0, 0, 320, 480), [wxTree], role="scroll pane")])


class WxClient(Client):
	toolkitName = "gtk"

	def accessibleAtPoint(self, node, x, y):
		return wxTree if node is lindaWindow else None


client = WxClient()
result["wxTree"] = repr(handler._hitTest([lindaWindow], None, 100, 100)) + " " + repr(
	handler._hitTest([lindaWindow], None, 100, 100) is wxTree
)
"""


@pytest.mark.rigSession("x11")
def test_aQtWindowsUppermostLayerHasThePointBeforeTheToolkitIsAsked(tmp_path: Path):
	done = harness.runChild(tmp_path, CODE)
	done.assertClean()
	value = done.value
	# The dialog's button over the chat, not the chat's message beneath it.
	assert value["cancel"] == "Cancel"
	# Where the dialog's own extents miss the point, Qt is asked from the box the dialog is in.
	assert value["dialogText"] == "Are you sure?"
	# Only the layer's bare shade is at the point: the layer, which covers the chat.
	assert value["chat"] == "layer"
	assert value["message"] == "chat message"
	assert value["attach"] == "Add attachment"
	# Neither the cover over the bar nor the field's own viewport: the field.
	assert value["field"] == "Write a message..."
	# Other toolkits are asked as before.
	assert value["otherToolkit"] == "chat message"
	# Where GTK finds no tab of the notebook at the point, the shown page holding it is looked in.
	assert value["terminal"] == ["Terminal", True]
	assert value["tab"] == "tab 1"
	# An answer already gone gives way to the shown children holding the point: the icon's cell.
	assert value["filesIcon"] == ".python-version. File"
	# A bare container covering the view gives way the same way.
	assert value["coveredFolder"] == "tiny-voca. Folder"
	# An answer that does not hold the point gives way to the child that does.
	assert value["searchButton"] == "Search Current Folder"
	# The box gives way to the button it is in.
	assert value["folderButton"] == "tinyVocaForScreenReading"
	# An open menu's item is what is at its point; a closed menu's gives way to the file beneath.
	assert value["openMenu"] == "Cut"
	assert value["closedMenu"] == "compile_strings.sh. File"
	# A desktop icon is its line with the whole name, where NVDA puts the mouse and on its picture.
	assert value["iconLine"] == "ChatGPT Application"
	assert value["iconPicture"] == "Chromium Application"
	assert value["iconCaption"] == "Chromium"
	# Beside the icons only the desktop is there.
	assert value["noIcon"] == "Desktop Icons 1"
	# Under GTK 3 an unnamed panel answered is kept: NVDA's own wx tree finds its items in it.
	assert value["wxTree"] == " True"


WIDE_CODE = """
from linuxPlatform.atspi import handler


class Node:
	def __init__(self, rect, children=()):
		self.rect = rect
		self.children = list(children)


# 200 shown children, each with 200 grandchildren, none of which holds the point.
wide = Node(
	(0, 0, 1920, 1200),
	[Node((0, 0, 1920, 1200), [Node((2000 + i, 0, 1, 1)) for i in range(200)]) for _ in range(200)],
)


class Client:
	def __init__(self, toolkit):
		self.toolkitName = toolkit
		self.calls = 0

	def toolkit(self, node):
		return self.toolkitName

	def children(self, node):
		return node.children

	def role(self, node):
		return "filler"

	def childCount(self, node):
		return len(node.children)

	def name(self, node):
		return "named"

	def extents(self, node):
		self.calls += 1
		return node.rect

	def states(self, node):
		return frozenset({"visible", "showing"})

	def accessibleAtPoint(self, node, x, y):
		return None


result = {}
for toolkit in ("gtk", "GTK", "Qt"):
	client = Client(toolkit)
	handler.client = lambda: client
	found = handler._hitTest([wide], None, 500, 500)
	result[toolkit] = [found is not None, client.calls]
result["limit"] = getattr(handler, "MAX_POINT_WORK", 800)
"""


@pytest.mark.rigSession("x11")
def test_aMissInAWideTreeLooksAtNoMoreNodesThanTheLookupsLimit(tmp_path: Path):
	"""One lookup on NVDA's main thread, in a tree of 200 shown children of 200 children each, none of
	which holds the point, made 40,000 calls for their extents. The whole lookup now has one limit."""
	done = harness.runChild(tmp_path, WIDE_CODE)
	done.assertClean()
	value = done.value
	limit = value["limit"]
	for toolkit in ("gtk", "GTK", "Qt"):
		found, calls = value[toolkit]
		# The window itself, the deepest found.
		assert found, toolkit
		# The window's own extents, and one at most for each node the lookup looks at.
		assert calls <= limit + 1, (toolkit, calls)
