"""With mouse tracking on, NVDA reads what the pointer comes to rest over in Chromium even where
Chromium's first answer for the point is a container: it answers at once from the boxes of its objects,
which an inline element does not hold its blocks in, and gives the object the page found there only when
asked again. On YouTube the pointer over Skip to main content or Search read only "section". Run under
the rig:

	LINDA_RIG_WM=marco nix develop . -c bash -c 'meson devenv -C build --workdir "$PWD" tests/linux/rig python3 -m pytest -q tests/linux/test_chromiumMouse.py'
"""

import time
from pathlib import Path

import chromiumSession
import desktopSession
import harness
import webSession
from desktopSession import DesktopSession
from test_mouse import centre, movePointer, pointerNow, trackingConfig

PAGE = harness.HERE / "fixtures" / "web" / "mouseInline.html"
TITLE = "Inline boxes"
STARTUP_BOUND = 60.0
#: Seconds by which what the pointer rests over is read.
READ_BOUND = 3.0


def pageNodeExtents(name: str) -> tuple[int, int, int, int]:
	"""The screen extents of the page's first object with this name, read through AT-SPI."""
	Atspi = desktopSession._atspi()

	def find(node, depth=0):
		if node.get_name() == name:
			return node
		for index in range(node.get_child_count() if depth < 40 else 0):
			child = node.get_child_at_index(index)
			if child is not None and (found := find(child, depth + 1)) is not None:
				return found
		return None

	desktop = Atspi.get_desktop(0)
	for appIndex in range(desktop.get_child_count()):
		app = desktop.get_child_at_index(appIndex)
		for index in range(app.get_child_count() if app else 0):
			window = app.get_child_at_index(index)
			if window is not None and (window.get_name() or "").startswith(TITLE) and (node := find(window)):
				rect = Atspi.Component.get_extents(node, Atspi.CoordType.SCREEN)
				return rect.x, rect.y, rect.width, rect.height
	raise AssertionError(f"no {name!r} on the page")


def heardWithin(desktop: DesktopSession, name: str, mark: int) -> None:
	"""Wait until NVDA has said something holding name since mark."""
	end = time.monotonic() + READ_BOUND
	while True:
		spoken = desktop.spokenSince(mark)
		if any(name in record for record in spoken):
			return
		if time.monotonic() >= end:
			raise AssertionError(f"NVDA did not say {name!r} within {READ_BOUND} s; it said {spoken}")
		time.sleep(0.1)


def test_pointerAtRestReadsWhatChromiumFindsLate(tmp_path: Path):
	webSession.requireBrowseLibraries()
	config = tmp_path / "nvda.ini"
	config.write_text(
		webSession.BROWSE_CONFIG.read_text() + trackingConfig(reportObjectRoleOnMouseEnter=True),
		encoding="utf-8",
	)
	with DesktopSession(tmp_path / "desktop") as desktop:
		chromiumSession.clearAccessibilityStatus()
		nvda = desktop.startNVDA(config)
		nvda.waitForLog("NVDA initialized", STARTUP_BOUND)
		chromiumSession.startChromium(desktop, PAGE.name)
		# The page is read through as it loads.
		desktop.expect("The page's content.", since=0, timeout=STARTUP_BOUND)
		# The mouse moved to a control browse mode is on goes to its middle, not to the corner of its box,
		# where a neighbour or an overlay may be, and which a rounded button does not hold.
		movePointer(5, 500)
		mark = desktop.mark()
		desktop.press("ctrl+Home")
		desktop.expect("button Guide", since=mark, timeout=READ_BOUND)
		time.sleep(0.5)
		desktop.press("Insert+KP_Divide")
		x, y, width, height = pageNodeExtents("Guide")
		end = time.monotonic() + READ_BOUND
		while pointerNow()[:2] != (x + width // 2, y + height // 2) and time.monotonic() < end:
			time.sleep(0.1)
		assert pointerNow()[:2] == (x + width // 2, y + height // 2), (pointerNow(), (x, y, width, height))
		# The role as an object is entered, and the text under the pointer: the search field has none.
		for name, heard in (
			("Guide", "Guide"),
			("Home page", "Home page"),
			("Search", "edit"),
			("Skip to main content", "Skip to main content"),
		):
			mark = desktop.mark()
			movePointer(*centre(pageNodeExtents(name)))
			heardWithin(desktop, heard, mark)
		nvda.process.terminate()
		nvda.waitForExit(20)
		nvda.assertClean(logNames=("nvda.log",))
