"""Linda moves the mouse pointer on GNOME through linda-keyd's absolute axes, finding where windows are
through its own GNOME Shell extension: the extension answers in a shell in safe mode; NVDA+Control+
numpad slash puts the pointer on the focused field of a GTK 3 window and of a GTK 4 one, as each
window's own pointer events say; and NVDA+numpad slash puts it on the navigator object.
"""

import json
from typing import TYPE_CHECKING

from ground import KERNEL_ROUTE, LOGS, WINDOW_TITLE, Mark

if TYPE_CHECKING:
	from ground import FakeKeyboard, Ground

UHID = "Ground uhid keyboard"
GTK4_TITLE = "Ground window 4"
EXTENSION = "/io/github/mudb0y/Linda/Shell"
INTERFACE = "io.github.mudb0y.Linda.Shell"
#: Seconds from a command to the pointer arriving in the window.
ARRIVES = 10


def extension(ground: "Ground", method: str) -> str:
	answer = ground.run(
		[
			"gdbus",
			"call",
			"--session",
			"--dest",
			"org.gnome.Shell",
			"--object-path",
			EXTENSION,
			"--method",
			f"{INTERFACE}.{method}",
		]
	)
	assert answer.returncode == 0, answer
	return answer.stdout.strip()


def openWindow(ground: "Ground", title: str, gtk4: bool) -> None:
	mark = Mark(0, ground.now())
	log = "app4" if gtk4 else "app"
	program = "ground-window4" if gtk4 else "ground-window"
	ground.start(
		"window4" if gtk4 else "window",
		[program, LOGS[log], title],
		env={"GDK_BACKEND": "wayland", "GROUND_RECORD_POINTER": "1"},
	)
	ground.waitFor(lambda: any(r["kind"] == "ready" for r in ground.records(log, mark)), title, 30)


def pointerReaches(ground: "Ground", log: str, mark: "Mark", what: str) -> dict:
	"""The first motion over the field after mark: the window writes every motion, so one made by the
	command is seen even where the pointer was over the field before it."""

	def onEntry() -> list[dict]:
		return [r for r in ground.records(log, mark) if r["kind"] == "pointer" and r["inEntry"]]

	try:
		return ground.waitFor(onEntry, f"the pointer on the field {what}", ARRIVES)[0]
	except AssertionError as e:
		moved = [r for r in ground.records(log) if r["kind"] == "pointer"]
		raise AssertionError(
			f"{e}; the window saw {moved}; the pointer is at {extension(ground, 'GetPointer')}; "
			f"windows {extension(ground, 'GetWindows')}\n{ground.lindaLogTail(30000)}"
		) from None


def moveToFocus(ground: "Ground", keyboard: "FakeKeyboard", log: str, title: str) -> None:
	ground.activate(title)
	mark = Mark(0, ground.now())
	keyboard.chord("KEY_INSERT", "KEY_LEFTCTRL", "KEY_KPSLASH")
	record = pointerReaches(ground, log, mark, f"of {title}")
	ground.machine.log(f"{title}: {json.dumps(record)}; pointer {extension(ground, 'GetPointer')}")


def run(ground: "Ground") -> None:
	with ground.subtest("the extension answers in a shell in safe mode"):
		assert ground.focus("facts")["unsafeMode"] is False
		ground.waitFor(
			lambda: (
				ground.run(
					[
						"gdbus",
						"introspect",
						"--session",
						"--dest",
						"org.gnome.Shell",
						"--object-path",
						EXTENSION,
					]
				).returncode
				== 0
			),
			"the extension",
			60,
		)
		ground.machine.log(f"layout {extension(ground, 'GetLayout')}")
	openWindow(ground, WINDOW_TITLE, gtk4=False)
	openWindow(ground, GTK4_TITLE, gtk4=True)
	ground.waitForHelper()
	keyboard = ground.uhidKeyboard(UHID)
	ground.activate(WINDOW_TITLE)
	ground.startLinda()
	ground.waitForLindaLog(KERNEL_ROUTE, timeout=30)
	ground.machine.log(f"windows {extension(ground, 'GetWindows')}")

	with ground.subtest("NVDA+Control+numpad slash puts the pointer on a GTK 3 window's focused field"):
		moveToFocus(ground, keyboard, "app", WINDOW_TITLE)

	with ground.subtest("NVDA+Control+numpad slash puts the pointer on a GTK 4 window's focused field"):
		moveToFocus(ground, keyboard, "app4", GTK4_TITLE)

	with ground.subtest("NVDA+numpad slash puts the pointer on the navigator object"):
		ground.activate(WINDOW_TITLE)
		mark = Mark(0, ground.now())
		keyboard.chord("KEY_INSERT", "KEY_KPSLASH")
		pointerReaches(ground, "app", mark, "by the navigator")
