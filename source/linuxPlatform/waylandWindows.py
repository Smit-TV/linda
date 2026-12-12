# A part of NonVisual Desktop Access (NVDA)
# Copyright (C) 2026 Linda contributors
# This file is covered by the GNU General Public License.
# See the file COPYING for more details.

"""Where windows and outputs are in a Wayland session, as the compositors that tell say it.

No Wayland client knows where its windows are, and every position AT-SPI gives there is measured from
its window's corner (see atspi.client.windowCoordinates). Placing the pointer on an object therefore
needs the window's place in the compositor's layout, which sway (through its i3-compatible IPC) and
Hyprland (through its request socket) tell any client of the session. Every position here is in the
layout's logical coordinates, the space a compositor maps an absolute pointer device's range onto.
GNOME and Plasma tell no ordinary client, and there isAvailable is False.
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


@dataclass(frozen=True)
class Window:
	"""A window's content area in the layout, without the compositor's decorations."""

	pid: int
	title: str
	x: int
	y: int
	width: int
	height: int
	focused: bool
	visible: bool


def compositor() -> str | None:
	"""sway or hyprland when the session's compositor is one whose layout is read here, or None."""
	if not displayServer.isWayland():
		return None
	name = displayServer.compositor()
	return name if name in ("sway", "hyprland") else None


def isAvailable() -> bool:
	return compositor() is not None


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
