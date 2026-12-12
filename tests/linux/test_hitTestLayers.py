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
