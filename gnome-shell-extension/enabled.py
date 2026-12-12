"""Add the Linda extension to GNOME Shell's enabled extensions, or take it out, through gsettings, which
holds whether or not GNOME Shell runs now: used by install.sh.

	python3 enabled.py add|remove UUID
"""

import ast
import subprocess
import sys


def get(key: str) -> list[str]:
	out = subprocess.run(
		["gsettings", "get", "org.gnome.shell", key], check=True, capture_output=True, text=True
	).stdout.strip()
	# An empty list is printed as "@as []".
	return [] if out.startswith("@as") else ast.literal_eval(out)


def put(key: str, value: list[str]) -> None:
	subprocess.run(["gsettings", "set", "org.gnome.shell", key, str(value)], check=True)


def main(command: str, uuid: str) -> None:
	enabled = get("enabled-extensions")
	if command == "add":
		if uuid not in enabled:
			put("enabled-extensions", [*enabled, uuid])
		disabled = get("disabled-extensions")
		if uuid in disabled:
			put("disabled-extensions", [u for u in disabled if u != uuid])
	elif command == "remove":
		if uuid in enabled:
			put("enabled-extensions", [u for u in enabled if u != uuid])
	else:
		raise SystemExit(f"enabled.py: unknown command {command!r}")


if __name__ == "__main__":
	main(*sys.argv[1:3])
