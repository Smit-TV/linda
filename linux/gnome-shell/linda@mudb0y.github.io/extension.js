// A part of Linda (NVDA ported to Linux)
// Copyright (C) 2026 Linda contributors
// This file is covered by the GNU General Public License.
// See the file COPYING for more details.

// Where windows, monitors and the pointer are, for Linda. In a Wayland session no client knows where
// its windows are, and every position AT-SPI gives is measured from a window's corner; GNOME Shell's
// own Introspect interface, which tells, answers only the portals and gnome-remote-desktop. This
// extension tells Linda the same over the shell's connection to the session bus, so that it can place
// the pointer on an object through linda-keyd's absolute axes. It reads and changes nothing else.

import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const OBJECT_PATH = '/io/github/mudb0y/Linda/Shell';
const INTERFACE = `
<node>
	<interface name="io.github.mudb0y.Linda.Shell">
		<method name="GetWindows">
			<arg type="s" direction="out" name="windows"/>
		</method>
		<method name="GetLayout">
			<arg type="(iiii)" direction="out" name="layout"/>
		</method>
		<method name="GetPointer">
			<arg type="(ii)" direction="out" name="pointer"/>
		</method>
		<property name="Version" type="u" access="read"/>
	</interface>
</node>`;
// Raised when what the interface tells changes, so that Linda can tell an older extension.
const VERSION = 1;

class LindaShell {
	get Version() {
		return VERSION;
	}

	// Every window on the screen, as JSON: its process, title, whether it has the focus and shows, its
	// frame (what the person sees, without shadows) and its buffer (the client's whole surface, shadows
	// included), each [x, y, width, height] in the stage's logical coordinates.
	GetWindows() {
		const windows = [];
		for (const actor of global.get_window_actors()) {
			const window = actor.get_meta_window();
			if (!window || window.get_window_type() === Meta.WindowType.DESKTOP)
				continue;
			const frame = window.get_frame_rect();
			const buffer = window.get_buffer_rect();
			windows.push({
				pid: window.get_pid(),
				title: window.get_title() ?? '',
				focused: window.has_focus(),
				visible: !window.minimized && window.showing_on_its_workspace(),
				frame: [frame.x, frame.y, frame.width, frame.height],
				buffer: [buffer.x, buffer.y, buffer.width, buffer.height],
			});
		}
		return JSON.stringify(windows);
	}

	// The box around every monitor, [x, y, width, height]: the stage, onto which Mutter maps an
	// absolute pointer device's range.
	GetLayout() {
		const display = global.display;
		let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
		for (let i = 0; i < display.get_n_monitors(); i++) {
			const r = display.get_monitor_geometry(i);
			left = Math.min(left, r.x);
			top = Math.min(top, r.y);
			right = Math.max(right, r.x + r.width);
			bottom = Math.max(bottom, r.y + r.height);
		}
		if (!Number.isFinite(left))
			return [0, 0, global.stage.width, global.stage.height];
		return [left, top, right - left, bottom - top];
	}

	GetPointer() {
		const [x, y] = global.get_pointer();
		return [x, y];
	}
}

export default class LindaExtension extends Extension {
	enable() {
		this._exported = Gio.DBusExportedObject.wrapJSObject(INTERFACE, new LindaShell());
		this._exported.export(Gio.DBus.session, OBJECT_PATH);
	}

	disable() {
		this._exported?.unexport();
		this._exported = null;
	}
}
