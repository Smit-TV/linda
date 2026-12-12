"""The place of an item of NVDA's own wx trees, such as NVDA's menu window on Wayland and the Input Gestures
dialog: wxGTK draws the tree itself, so the item NVDA presents is made from wx, and had no location, so
that moving the mouse to it said "Object has no location". It is the item's row as wx draws it, in the
space the tree's accessible panel is measured in, and in a Wayland session the pointer goes there through
the panel's window. Run under the rig:

	nix develop . -c bash -c 'meson devenv -C build --workdir "$PWD" tests/linux/rig python3 -m pytest -q tests/linux/test_wxTreeItemLocation.py'
"""

from pathlib import Path

import harness
import pytest


def run(tmpPath: Path, code: str, env: dict[str, str | None] | None = None) -> dict:
	done = harness.runChild(tmpPath, code, env=env)
	done.assertClean()
	return done.value


@pytest.mark.rigSession("x11")
def test_itemBoxPlacesTheRowInThePanelsSpace(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		from appModules.nvda import itemBox

		result = {
			# The panel is the client area: the row is where wx puts it in there.
			"client": itemBox((100, 50, 300, 200), (300, 200), (1, 1), (4, 20, 120, 18)),
			# The panel is the whole window, a border around the client area.
			"window": itemBox((100, 50, 302, 202), (300, 200), (1, 1), (4, 20, 120, 18)),
		}
		""",
	)
	assert value["client"] == [104, 70, 120, 18]
	assert value["window"] == [105, 71, 120, 18]


@pytest.mark.rigSession("x11")
def test_aTreeItemHasTheLocationOfItsRowInItsTreesPanel(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		import wx

		from appModules.nvda import NvdaGtkWxTreeItem
		from locationHelper import RectLTWH

		app = wx.App.Get() or wx.App()
		frame = wx.Frame(None, title="Tree")
		tree = wx.TreeCtrl(frame, style=wx.TR_HIDE_ROOT | wx.TR_HAS_BUTTONS | wx.TR_SINGLE)
		root = tree.AddRoot("root")
		first = tree.AppendItem(root, "General")
		second = tree.AppendItem(root, "Speech")
		frame.SetClientSize(300, 200)
		frame.Show()
		wx.Yield()


		class Panel:
			def __init__(self, location):
				self.location = location
				self.node = None


		width, height = tree.GetClientSize()
		panel = Panel(RectLTWH(1000, 500, width, height))
		result = {}
		for name, item in (("first", first), ("second", second)):
			obj = NvdaGtkWxTreeItem(tree=tree, item=item, treeObject=panel)
			bounds = tree.GetBoundingRect(item)
			result[name] = {"location": list(obj.location), "bounds": list(bounds)}
		panel.location = None
		result["withoutPanel"] = NvdaGtkWxTreeItem(tree=tree, item=first, treeObject=panel).location
		frame.Destroy()
		""",
	)
	for name in ("first", "second"):
		x, y, width, height = value[name]["bounds"]
		assert value[name]["location"] == [1000 + x, 500 + y, width, height]
	# The second row is below the first.
	assert value["second"]["location"][1] > value["first"]["location"][1]
	assert value["withoutPanel"] is None


@pytest.mark.rigSession("x11")
def test_onWaylandTheMouseGoesToAnItemThroughItsPanelsWindow(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		import api  # noqa: F401  NVDAObjects is imported through api.
		from linuxPlatform import pointer, shellWindows
		from linuxPlatform.atspi import client as atspiClient
		from NVDAObjects.AtSpi import WindowRect


		class Item:
			# Made from what wx knows: no AT-SPI node of its own.
			def __init__(self, location):
				self.location = location


		class NoPlace:
			@property
			def location(self):
				raise NotImplementedError


		asked = []
		atspiClient.WindowExtents.window = property(lambda self: "panelWindow")
		shellWindows.screenPoint = lambda node, x, y: asked.append(node) or (x + 390, y + 328)
		item = Item(WindowRect.fromExtents(atspiClient.WindowExtents((10, 20, 100, 18), "panelNode")))
		result = {
			"item": list(pointer.navigatorScreenPoint(item, 60, 29)),
			"asked": asked,
			# Neither AT-SPI's nor in a window: the screen's place.
			"noPlace": list(pointer.navigatorScreenPoint(NoPlace(), 5, 6)),
		}
		""",
		env={
			"LINDA_SESSION_TYPE": "wayland",
			"XDG_CURRENT_DESKTOP": "GNOME",
			"XDG_SESSION_TYPE": None,
			"WAYLAND_DISPLAY": None,
		},
	)
	assert value["item"] == [450, 357]
	assert value["asked"] == ["panelWindow"]
	assert value["noPlace"] == [5, 6]
