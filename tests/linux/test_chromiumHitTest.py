"""The object at a point in Chromium where Chromium answers with an unnamed container: the tree is the
one YouTube's top bar gave in Chromium under GNOME Shell 51, in its window's space, and Chromium's
answers are those it gave there. The mouse over YouTube's Search, Skip navigation or voice search
button read only "section". Run under the rig:

	nix develop . -c bash -c 'meson devenv -C build --workdir "$PWD" tests/linux/rig python3 -m pytest -q tests/linux/test_chromiumHitTest.py'
"""

from pathlib import Path

import harness
import pytest

CODE = """
import time

from linuxPlatform.atspi import handler


class Node:
	def __init__(self, name, rect, children=(), role="section", shown=True):
		self.name = name
		self.role = role
		self.rect = rect
		self.children = list(children)
		self.shown = shown
		self.parent = None
		for child in self.children:
			child.parent = self

	def __repr__(self):
		return f"{self.role} {self.name}".strip()


def icon(rect):
	return Node("", rect, [Node("", rect)])


guide = Node("Guide", (24, 44, 24, 24), [icon((24, 44, 24, 24))], role="toggle button")
logoIcon = Node("", (56, 28, 131, 56))
logo = Node("YouTube Premium Home", (56, 28, 131, 56), [Node("", (56, 28, 131, 56), [logoIcon])], role="link")
skip = Node("Skip navigation", (185, 40, 128, 40), [Node("Skip navigation", (201, 52, 96, 16), role="static")], role="button")
skipWrapper = Node("", (185, 40, 128, 40), [skip, Node("", (185, 80, 128, 0), shown=False)])
start = Node("", (16, 28, 169, 56), [guide, Node("", (56, 28, 129, 56), [logo]), skipWrapper])
combo = Node("Search", (651, 44, 516, 24), role="combo box")
box = Node("", (634, 36, 537, 40), [Node("", (651, 44, 516, 24), [combo], role="form")])
searchButton = Node("Search", (1170, 36, 65, 40), [icon((1192, 44, 24, 24))], role="button")
voice = Node("Search with your voice", (1250, 36, 41, 40), role="button")
voiceWrapper = Node("", (1250, 36, 41, 40), [voice, Node("tooltip", (1194, 84, 97, 0), role="tool tip", shown=False)])
center = Node("", (602, 36, 633, 40), [Node("", (602, 36, 633, 40), [box, searchButton], role="landmark"), voiceWrapper])
bar = Node("", (0, 28, 1905, 56), [Node("", (0, 28, 1905, 56), [start, center], role="landmark")])
# The page's top bar is fixed inside a container below it.
# A video's card: its More actions button stands out above the box of its details, into the card's
# preview, which Chromium gives for the button's top.
more = Node("More actions", (1306, 467, 41, 41), role="button")
details = Node("", (808, 473, 529, 45), [Node("", (808, 473, 529, 45), [Node("Video title", (852, 473, 306, 23), role="heading"), Node("", (1306, 467, 41, 41), [more])])])
preview = Node("", (796, 152, 553, 322), [Node("", (806, 163, 533, 299), role="video", shown=False)])
card = Node("", (808, 164, 529, 354), [preview, details])
grid = Node("", (256, 140, 1633, 5013), [Node("", (264, 164, 529, 354), [Node("", (264, 164, 529, 354))]), card])
below = Node("", (0, 84, 1905, 5085), [Node("", (0, 28, 1905, 56), [bar]), Node("", (240, 84, 1665, 5069), [grid])])
page = Node("", (0, 28, 1905, 5141), [Node("", (0, 28, 1905, 5141)), below])
root = Node("", (0, 28, 1905, 5141), [page])
document = Node("YouTube", (0, 28, 1920, 1143), [root], role="document web")
top = Node("YouTube", (0, 0, 1920, 1171), [Node("", (0, 0, 1920, 1171), [document], role="panel")], role="frame")

#: Chromium's answers from the window, by point.
answers = {}


class Client:
	toolkitName = "Chromium"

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
		return answers.get((x, y)) if node is top else None


client = Client()
handler.client = lambda: client


def at(x, y, answer):
	answers[(x, y)] = answer
	return repr(handler._hitTest([top], None, x, y))


result = {
	# Chromium's own answers from the page.
	"voice": at(1250, 36, voiceWrapper),
	"skip": at(185, 40, skipWrapper),
	"searchEdge": at(1170, 36, box),
	"logo": at(121, 56, logoIcon),
	"guide": at(40, 57, guide.children[0].children[0]),
	# Its first answer, from its objects' boxes, which does not reach the top bar.
	"firstAnswer": at(1202, 56, page.children[0]),
	"thumbnail": at(300, 300, grid.children[0].children[0]),
	"moreFromCard": at(1306, 467, card),
	"moreFromPreview": at(1309, 470, preview),
	"control": at(908, 56, combo),
	"guess": handler._isBareContainer(client, page.children[0]),
}
# Asked for a mouse at rest: its guess first, then the page's answer.
asks = []


def late(node, x, y):
	if node is not top:
		return None
	asks.append((x, y))
	return page.children[0] if len(asks) == 1 else voiceWrapper


client.accessibleAtPoint = late
result["atRest"] = [repr(handler.nodeAtPointAtRest(top, 1250, 36)), len(asks)]
# Where only a container is there, it is asked again for a short while and no longer.
client.accessibleAtPoint = lambda node, x, y: page.children[0] if node is top else None
began = time.monotonic()
result["onlyContainer"] = repr(handler.nodeAtPointAtRest(top, 1202, 56))
result["waited"] = time.monotonic() - began
del client.accessibleAtPoint
client.toolkitName = "gtk"
result["otherToolkit"] = at(185, 40, skipWrapper)
"""


@pytest.mark.rigSession("x11")
def test_chromiumsUnnamedContainerGivesWayToTheControlAtThePoint(tmp_path: Path):
	done = harness.runChild(tmp_path, CODE)
	done.assertClean()
	value = done.value
	# A wrapper of a control's size: the control in it.
	assert value["voice"] == "button Search with your voice"
	assert value["skip"] == "button Skip navigation"
	# The search box's container, whose edge is the Search button's: the button beside it.
	assert value["searchEdge"] == "button Search"
	# An icon: the control holding it.
	assert value["logo"] == "link YouTube Premium Home"
	assert value["guide"] == "toggle button Guide"
	# The page's section, the top bar not found from it: the guess stays, to be asked for again.
	assert value["firstAnswer"] == "section"
	assert value["guess"] is True
	# Nothing but an unnamed container is there.
	assert value["thumbnail"] == "section"
	assert value["control"] == "combo box Search"
	# A control standing out of its container's box, near Chromium's answer.
	assert value["moreFromCard"] == "button More actions"
	assert value["moreFromPreview"] == "button More actions"
	assert value["otherToolkit"] == "section"
	assert value["atRest"] == ["button Search with your voice", 2]
	assert value["onlyContainer"] == "section"
	assert 0.3 < value["waited"] < 2
