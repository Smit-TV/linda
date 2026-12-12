# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2026 Linda contributors
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Where windows and outputs are in a Wayland session, as the compositors that tell say it.

No Wayland client knows where its windows are, and every position AT-SPI gives there is measured from
its window's corner (see atspi.client.windowCoordinates). Placing the pointer on an object therefore
needs the window's place in the compositor's layout, which sway (through its i3-compatible IPC) and
Hyprland (through its request socket) tell any client of the session. GNOME Shell tells only its
portals, so Linda ships an extension of its own, linux/gnome-shell, which tells it over the shell's
connection to the session bus (see gnomeExtension). Every position here is in the layout's logical
coordinates, the space a compositor maps an absolute pointer device's range onto. Plasma tells no
ordinary client, and there isAvailable is False.
"""

import json
import os
import socket
import struct
from dataclasses import dataclass

from linuxPlatform import displayServer

#: Seconds a compositor has to answer one request.
TIMEOUT = 1.0
#: The largest answer read, against a compositor that never ends one.
MAX_ANSWER = 16 * 1024 * 1024
_I3_MAGIC = b"i3-ipc"
_I3_HEADER = struct.Struct("<II")
_I3_GET_OUTPUTS, _I3_GET_TREE = 3, 4


#: The GNOME Shell extension's own name, its bus name and object, and its interface.
GNOME_EXTENSION = "linda@mudb0y.github.io"
GNOME_BUS_NAME = "org.gnome.Shell"
GNOME_PATH = "/io/github/mudb0y/Linda/Shell"
GNOME_INTERFACE = "io.github.mudb0y.Linda.Shell"
#: Pixels a window's own size may differ from a rectangle the compositor gives and still be that one.
SIZE_SLACK = 2


@dataclass(frozen=True)
class Window:
	"""A window in the layout: its frame, what the person sees of it, without the compositor's
	decorations and shadows; and its buffer, the client's whole surface, which can have shadows around
	the frame, and which is the frame where the compositor does not tell it apart."""

	pid: int
	title: str
	x: int
	y: int
	width: int
	height: int
	focused: bool
	visible: bool
	buffer: tuple[int, int, int, int] | None = None

	def origin(self, own: tuple[int, int, int, int] | None) -> tuple[int, int]:
		"""Where the point the window's accessible positions are measured from is in the layout.

		own is the top-level accessible's extents in its own space. A toolkit measures from the corner of
		its whole surface (GTK 3, shadows included), from its frame (GTK 4), or from the content it draws
		inside decorations of its own (Qt's title bar): the rectangle whose size is own's is the one, and
		otherwise the content is taken to sit in the frame's middle across and at its bottom, borders
		alike on three sides and a title bar above.
		"""
		frame = (self.x, self.y, self.width, self.height)
		if not own:
			return self.x, self.y
		ownX, ownY, ownWidth, ownHeight = own
		for rect in (frame, self.buffer):
			if rect and abs(rect[2] - ownWidth) <= SIZE_SLACK and abs(rect[3] - ownHeight) <= SIZE_SLACK:
				return rect[0] - ownX, rect[1] - ownY
		border = max(0, (self.width - ownWidth) // 2)
		top = max(0, self.height - ownHeight - border)
		return self.x + border - ownX, self.y + top - ownY


def compositor() -> str | None:
	"""sway, hyprland or gnome when the session's compositor is one whose layout is read here, or None."""
	if not displayServer.isWayland():
		return None
	name = displayServer.compositor()
	return name if name in ("sway", "hyprland", "gnome") else None


def isAvailable() -> bool:
	"""Whether the compositor is one that can tell; on GNOME, whether or not the extension is on."""
	return compositor() is not None


def _gnomeCall(method: str):
	"""The answer of the extension's method, unpacked; raises OSError when it does not answer."""
	from gi.repository import Gio, GLib

	try:
		bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
		reply = bus.call_sync(
			GNOME_BUS_NAME,
			GNOME_PATH,
			GNOME_INTERFACE,
			method,
			None,
			None,
			Gio.DBusCallFlags.NO_AUTO_START,
			int(TIMEOUT * 1000),
			None,
		)
	except GLib.Error as e:
		raise OSError(e.message) from e
	return reply.unpack()[0]


def gnomeWindows(answer: str) -> list[Window]:
	"""The extension's GetWindows: JSON of each window with its frame and buffer."""
	found = []
	for window in json.loads(answer):
		x, y, width, height = (int(v) for v in window["frame"])
		buffer = window.get("buffer")
		found.append(
			Window(
				pid=int(window.get("pid") or 0),
				title=window.get("title") or "",
				x=x,
				y=y,
				width=width,
				height=height,
				focused=bool(window.get("focused")),
				visible=bool(window.get("visible", True)),
				buffer=tuple(int(v) for v in buffer) if buffer and len(buffer) == 4 else None,
			),
		)
	return found


def _receive(sock: socket.socket, size: int) -> bytes:
	data = bytearray()
	while len(data) < size:
		chunk = sock.recv(size - len(data))
		if not chunk:
			raise OSError("the compositor closed its socket mid-answer")
		data += chunk
	return bytes(data)


def _i3Request(kind: int) -> object:
	path = os.environ.get("SWAYSOCK") or os.environ.get("I3SOCK")
	if not path:
		raise OSError("no sway socket")
	with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
		sock.settimeout(TIMEOUT)
		sock.connect(path)
		sock.sendall(_I3_MAGIC + _I3_HEADER.pack(0, kind))
		header = _receive(sock, len(_I3_MAGIC) + _I3_HEADER.size)
		if not header.startswith(_I3_MAGIC):
			raise OSError("the sway socket answered something else")
		size, _kind = _I3_HEADER.unpack(header[len(_I3_MAGIC) :])
		if size > MAX_ANSWER:
			raise OSError("the sway answer is too large")
		return json.loads(_receive(sock, size))


def _hyprlandRequest(command: str) -> object:
	signature = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
	runtimeDir = os.environ.get("XDG_RUNTIME_DIR")
	if not signature or not runtimeDir:
		raise OSError("no Hyprland socket")
	with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
		sock.settimeout(TIMEOUT)
		sock.connect(os.path.join(runtimeDir, "hypr", signature, ".socket.sock"))
		sock.sendall(f"j/{command}".encode())
		data = bytearray()
		while chunk := sock.recv(65536):
			data += chunk
			if len(data) > MAX_ANSWER:
				raise OSError("the Hyprland answer is too large")
		return json.loads(data)


def swayWindows(tree: dict) -> list[Window]:
	"""Every window in sway's tree, as GET_TREE gives it: a node with a process. Its content is
	window_rect, measured from the node's own rect."""
	found: list[Window] = []

	def walk(node: dict) -> None:
		if node.get("pid") and node.get("type") in ("con", "floating_con"):
			rect, inner = node.get("rect") or {}, node.get("window_rect") or {}
			found.append(
				Window(
					pid=int(node["pid"]),
					title=node.get("name") or "",
					x=int(rect.get("x", 0)) + int(inner.get("x", 0)),
					y=int(rect.get("y", 0)) + int(inner.get("y", 0)),
					width=int(inner.get("width") or rect.get("width", 0)),
					height=int(inner.get("height") or rect.get("height", 0)),
					focused=bool(node.get("focused")),
					visible=bool(node.get("visible", True)),
				),
			)
		for child in (node.get("nodes") or []) + (node.get("floating_nodes") or []):
			walk(child)

	walk(tree)
	return found


def swayLayout(outputs: list[dict]) -> tuple[int, int, int, int] | None:
	"""The box around sway's active outputs, from GET_OUTPUTS."""
	return _box(output["rect"] for output in outputs if output.get("active") and output.get("rect"))


def hyprlandWindows(clients: list[dict]) -> list[Window]:
	"""Every mapped window in Hyprland's clients; the focused one is first in its focus history."""
	found = []
	for client in clients:
		if not client.get("mapped", True) or not client.get("pid") or len(client.get("at") or ()) != 2:
			continue
		(x, y), (width, height) = client["at"], client.get("size") or (0, 0)
		found.append(
			Window(
				pid=int(client["pid"]),
				title=client.get("title") or "",
				x=int(x),
				y=int(y),
				width=int(width),
				height=int(height),
				focused=client.get("focusHistoryID") == 0,
				visible=not client.get("hidden", False),
			),
		)
	return found


def hyprlandLayout(monitors: list[dict]) -> tuple[int, int, int, int] | None:
	"""The box around Hyprland's monitors, whose width and height are in pixels, before their scale
	and their transform, of which the odd ones turn them a quarter."""
	rects = []
	for monitor in monitors:
		if monitor.get("disabled"):
			continue
		scale = float(monitor.get("scale") or 1.0)
		width, height = monitor.get("width", 0) / scale, monitor.get("height", 0) / scale
		if int(monitor.get("transform", 0)) % 2:
			width, height = height, width
		rects.append({"x": monitor.get("x", 0), "y": monitor.get("y", 0), "width": width, "height": height})
	return _box(rects)


def _box(rects) -> tuple[int, int, int, int] | None:
	rects = list(rects)
	if not rects:
		return None
	left = min(r["x"] for r in rects)
	top = min(r["y"] for r in rects)
	right = max(r["x"] + r["width"] for r in rects)
	bottom = max(r["y"] + r["height"] for r in rects)
	if right <= left or bottom <= top:
		return None
	return round(left), round(top), round(right - left), round(bottom - top)


def windows() -> list[Window]:
	"""Every window the compositor tells of, or none when it tells nothing."""
	try:
		match compositor():
			case "sway":
				return swayWindows(_i3Request(_I3_GET_TREE))
			case "hyprland":
				return hyprlandWindows(_hyprlandRequest("clients"))
			case "gnome":
				return gnomeWindows(_gnomeCall("GetWindows"))
	except (OSError, ValueError, KeyError, TypeError):
		pass
	return []


def layout() -> tuple[int, int, int, int] | None:
	"""Left, top, width and height of the box around all outputs, or None when not told."""
	try:
		match compositor():
			case "sway":
				return swayLayout(_i3Request(_I3_GET_OUTPUTS))
			case "hyprland":
				return hyprlandLayout(_hyprlandRequest("monitors"))
			case "gnome":
				return _box([dict(zip(("x", "y", "width", "height"), _gnomeCall("GetLayout"), strict=True))])
	except (OSError, ValueError, KeyError, TypeError):
		pass
	return None


def find(candidates: list[Window], pid: int, title: str | None) -> Window | None:
	"""The window of process pid that an accessible's top-level, named title, most likely is: one of
	that title before others, the focused one before others, then one that shows."""
	mine = [w for w in candidates if w.pid == pid]
	if title:
		mine = [w for w in mine if w.title == title] or mine
	if not mine:
		return None
	return max(mine, key=lambda w: (w.focused, w.visible))
