"""The GNOME Shell extension's files, as a package installs them: copied as they are into GNOME Shell's
extensions folder, with one version for the extension and its D-Bus interface, and the GNOME Shell
versions it was tested on written down beside the ones it says it runs on.

nix develop . -c tests/linux/rig python3 -m pytest tests/linux/test_gnomeShellExtensionFiles.py
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "gnome-shell-extension"
EXTENSION = SOURCE / "linda@getlinda.github.io"


def metadata() -> dict:
	return json.loads((EXTENSION / "metadata.json").read_text(encoding="utf-8"))


def test_theExtensionIsOnlyFilesAPackageCopies():
	"""Nothing to build or compile, such as a GSettings schema, so a package copies the folder as it is."""
	assert sorted(path.name for path in EXTENSION.iterdir()) == [
		"access.js",
		"extension.js",
		"metadata.json",
		"service.js",
	]
	assert metadata()["uuid"] == EXTENSION.name


def test_theInterfacesVersionIsTheExtensionsOwn():
	"""The interface answers the version in metadata.json, which the README gives, and which is as high as
	every version Linda asks the extension for."""
	version = metadata()["version"]
	assert isinstance(version, int) and version >= 1
	script = (EXTENSION / "extension.js").read_text(encoding="utf-8")
	assert re.search(r"new LindaService\(.*\bthis\.metadata\.version\)", script)
	assert not re.search(r"\bVERSION\s*=\s*\d", script), "the extension keeps a second version of its own"
	readme = (SOURCE / "README.md").read_text(encoding="utf-8")
	assert re.search(rf"the interface's version, now {version}\.", readme)
	linda = (ROOT / "source" / "linuxPlatform" / "shellWindows.py").read_text(encoding="utf-8")
	asked = [int(number) for number in re.findall(r"^\w+_VERSION = (\d+)$", linda, re.MULTILINE)]
	assert all(number <= version for number in asked), (asked, version)


def test_theTestedShellVersionsAreTheOnesItRunsOn():
	"""Each GNOME Shell version metadata.json lists is named in the README as tested."""
	readme = (SOURCE / "README.md").read_text(encoding="utf-8")
	tested = re.search(r"It has been tested on GNOME Shell ([^.]+(?:\.\d+\))?)", readme)
	assert tested, "the README does not say which GNOME Shell versions were tested"
	for shell in metadata()["shell-version"]:
		assert re.search(rf"\b{re.escape(shell)}\b", tested.group(1)), shell
