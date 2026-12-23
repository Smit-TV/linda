"""The LightDM wrapper keeps the greeter in charge, including its Orca toggle."""

import os
import subprocess
import sys
import time
from pathlib import Path

import harness
import pytest


def _script(path: Path, text: str) -> Path:
	path.parent.mkdir(exist_ok=True, parents=True)
	path.write_text("#!/bin/sh\n" + text)
	path.chmod(0o755)
	return path


@pytest.mark.parametrize("name", ["lightdm-gtk-greeter", "slick-greeter"])
@pytest.mark.parametrize("state", ["silent", "failed", "disabled", "removed", "upgraded"])
def test_greeterCanAlwaysStartFallback(tmp_path: Path, name: str, state: str):
	harness.requireRig()
	# Exercise the exact script copied by the administrator, with only system paths relocated.
	root = tmp_path / "fake root"
	root.mkdir()
	wrapper = root / "linda-lightdm"
	installed = harness.ROOT / "linux" / "lightdm"
	template = (installed / "linda-lightdm").read_text()
	# Quote the staged paths just as a shell would quote a path from a variable.
	template = template.replace("/usr/bin/python3", sys.executable)
	for directory in ("/usr/lib/", "/usr/libexec/", "/etc/lightdm/"):
		template = template.replace(directory, '"' + str(root) + '"' + directory)
	wrapper.write_text(template)
	wrapper.chmod(0o755)
	launcher = root / "usr/lib/linda-gdm/launch.py"
	launcher.parent.mkdir(parents=True)
	flag = root / "etc/lightdm/lightdm.conf.d/50-linda.conf"
	flag.parent.mkdir(parents=True)
	if state != "disabled":
		flag.write_text((installed / flag.name).read_text())
	if state != "removed":
		launcher.write_text(
			"""
import os, signal, sys
from pathlib import Path
assert sys.argv[1:] == ["--lightdm-reader", str(os.getppid())]
assert os.environ["XDG_SESSION_CLASS"] == "greeter"
assert os.environ["DBUS_SESSION_BUS_ADDRESS"] == os.environ["EXPECTED_BUS"]
assert sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
Path("started").write_text(str(os.getpid()))
if os.environ["STATE"] == "failed":
	sys.exit(1)
signal.pause()
"""
		)
	if state == "upgraded":
		# A live display manager may keep using its existing wrapper after an upgrade.
		launcher.write_text(launcher.read_text().replace("signal.pause()", 'Path("upgrade").touch()'))
	_script(
		root / "usr/lib/lightdm/lightdm-greeter-session",
		'export USED_DISTRO_SESSION=yes\nexec "$@"\n',
	)
	_script(
		tmp_path / "orca",
		'printf "%s" "$1" > fallback\n',
	)
	greeter = _script(
		tmp_path / name,
		"""
test "$USED_DISTRO_SESSION" = yes || exit 1
test "$DBUS_SESSION_BUS_ADDRESS" = "$EXPECTED_BUS" || exit 2
test "$#" = 2 && test "$1" = "argument with spaces" && test "$2" = "--example" || exit 3
case "$STATE" in
	silent|failed|upgraded)
		for i in $(seq 1 100); do [ -s started ] && break; sleep 0.02; done
		test -s started || exit 4
		;;
esac
if [ "$STATE" = silent ]; then kill -0 "$(cat started)" || exit 5; fi
orca --replace || exit 6
if [ "$STATE" = silent ]; then kill "$(cat started)"; fi
exit 37
""",
	)
	env = dict(
		os.environ,
		PATH=f"{tmp_path}:{os.environ['PATH']}",
		STATE=state,
		EXPECTED_BUS=os.environ["DBUS_SESSION_BUS_ADDRESS"],
	)
	done = subprocess.run(
		[wrapper, greeter, "argument with spaces", "--example"],
		cwd=tmp_path,
		env=env,
		timeout=10,
		check=False,
	)
	assert done.returncode == 37
	assert (tmp_path / "fallback").read_text() == "--replace"
	assert (tmp_path / "started").exists() == (state not in ("disabled", "removed"))
	if state == "upgraded":
		deadline = time.monotonic() + 2
		while not (tmp_path / "upgrade").exists():
			assert time.monotonic() < deadline
			time.sleep(0.01)
