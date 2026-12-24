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
		pointer.desktopBounds = lambda: (0, 0, 1280, 1024)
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


@pytest.mark.rigSession("x11")
def test_theMouseOverATreeIsOnTheItemWxDrawsThere(tmp_path: Path):
	"""The mouse over NVDA's menu window on Wayland read "tree view" for each of its items: the item wx
	draws at the point is the object there, found through the reverse of itemBox."""
	value = run(
		tmp_path,
		"""
		import wx

		from appModules import nvda
		from linuxPlatform import ownGui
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
		ownGui.focusedTree = lambda: tree


		class Panel:
			def __init__(self, location):
				self.location = location
				self.node = None


		width, height = tree.GetClientSize()
		panel = Panel(RectLTWH(1000, 500, width, height))


		def at(x, y):
			found = nvda.NvdaGtkWxTree.objectFromPointRedirect(panel, x, y)
			return found.name if found is not None else None


		result = {"clientPoint": nvda.clientPoint((100, 50, 302, 202), (300, 200), (1, 1), (105, 71))}
		for name, item in (("first", first), ("second", second)):
			x, y, w, h = tree.GetBoundingRect(item)
			result[name] = at(1000 + x + w // 2, 500 + y + h // 2)
		x, y, w, h = tree.GetBoundingRect(second)
		result["belowItems"] = at(1000 + x + 5, 500 + y + h * 3)
		ownGui.focusedTree = lambda: None
		result["noTree"] = at(1000 + x + 5, 500 + y + 2)
		frame.Destroy()
		""",
	)
	assert value["clientPoint"] == [4, 20]
	assert value["first"] == "General"
	assert value["second"] == "Speech"
	# Below the last item, the tree itself.
	assert value["belowItems"] is None
	assert value["noTree"] is None


@pytest.mark.rigSession("x11")
def test_onWaylandTheObjectUnderTheMouseIsRedirected(tmp_path: Path):
	value = run(
		tmp_path,
		"""
		import api  # noqa: F401  NVDAObjects is imported through api.
		from linuxPlatform import pointer, shellWindows
		from linuxPlatform.atspi import handler


		class Obj:
			beTransparentToMouse = False

			def __init__(self, name, redirect=None):
				self.name = name
				self._redirect = redirect

			def objectFromPointRedirect(self, x, y):
				asked.append((x, y))
				return self._redirect


		asked = []
		item = Obj("item")
		tree = Obj("tree view", item)
		shellWindows.shellNodeAt = lambda x, y: None
		shellWindows.windowPoint = lambda x, y: ("top", x - 800, y - 410)
		handler._hitTest = lambda windows, active, x, y: "panel"
		handler.getObject = lambda node: tree
		obj, x, y = pointer.objectAtScreenPoint(960, 497)
		result = {"redirected": [obj.name, x, y], "asked": list(asked)}
		handler.getObject = lambda node: Obj("button")
		result["plain"] = pointer.objectAtScreenPoint(960, 497)[0].name
		""",
	)
	assert value["redirected"] == ["item", 160, 87]
	assert value["asked"] == [[160, 87]]
	assert value["plain"] == "button"
