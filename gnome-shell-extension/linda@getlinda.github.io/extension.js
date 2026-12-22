// Linda screen reader support for GNOME Shell.
//
// In a Wayland session no program but the compositor knows where the windows are on the screen, or
// where the mouse pointer is: AT-SPI gives each object's place in its own window only. This extension
// answers both on the session bus, on GNOME Shell's own name, so that Linda can put the pointer on an
// object and find the object under the pointer.
//
//   bus name     org.gnome.Shell
//   object path  /org/gnome/Shell/Extensions/Linda
//   interface    org.gnome.Shell.Extensions.Linda
//
// GetWindows answers every window GNOME Shell manages, bottom of the stack first, each an a{sv} of:
//   id t, pid i, title s, wmClass s, clientType s ("wayland" or "x11"), windowType i (Meta.WindowType),
//   focused b, visible b (shown on the active workspace, not minimised),
//   frame (iiii): the window as it is seen, its decorations included and shadows left out,
//   buffer (iiii): the whole surface the program draws, shadows included,
//   client (iiii): the part the program draws its own content in, the window manager's decorations
//                  left out,
// each x, y, width and height in the desktop's logical pixels, as the absolute pointer is mapped.
// GetPointer answers where the pointer is, x and y in the same pixels.
//
// Nothing here moves the pointer, reads what is typed, or keeps anything: it only answers questions.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const OBJECT_PATH = '/org/gnome/Shell/Extensions/Linda';

const INTERFACE = `
<node>
  <interface name="org.gnome.Shell.Extensions.Linda">
    <method name="GetWindows">
      <arg type="aa{sv}" direction="out" name="windows"/>
    </method>
    <method name="GetPointer">
      <arg type="i" direction="out" name="x"/>
      <arg type="i" direction="out" name="y"/>
    </method>
    <property name="Version" type="u" access="read"/>
  </interface>
</node>`;

function rectVariant(rect) {
    return new GLib.Variant('(iiii)', [rect.x, rect.y, rect.width, rect.height]);
}

function clientRect(window, frame) {
    try {
        return window.frame_rect_to_client_rect(frame);
    } catch (e) {
        // An older Mutter without it: the frame is the nearest there is.
        return frame;
    }
}

function describe(window, activeWorkspace) {
    const frame = window.get_frame_rect();
    const isWayland = window.get_client_type() === Meta.WindowClientType.WAYLAND;
    const visible = !window.minimized &&
        window.showing_on_its_workspace() &&
        (window.is_on_all_workspaces() || window.located_on_workspace(activeWorkspace));
    return {
        id: new GLib.Variant('t', window.get_id()),
        pid: new GLib.Variant('i', window.get_pid()),
        title: new GLib.Variant('s', window.get_title() ?? ''),
        wmClass: new GLib.Variant('s', window.get_wm_class() ?? ''),
        clientType: new GLib.Variant('s', isWayland ? 'wayland' : 'x11'),
        windowType: new GLib.Variant('i', window.get_window_type()),
        focused: new GLib.Variant('b', window.has_focus()),
        visible: new GLib.Variant('b', visible),
        frame: rectVariant(frame),
        buffer: rectVariant(window.get_buffer_rect()),
        client: rectVariant(clientRect(window, frame)),
    };
}

class LindaService {
    constructor(version) {
        this._version = version;
    }

    // The version of the interface, which Linda asks to know what it may call. It is the extension's
    // own version in metadata.json, so that the two are always changed together.
    get Version() {
        return this._version;
    }

    GetWindows() {
        const activeWorkspace = global.workspace_manager.get_active_workspace();
        // The window actors are in stacking order, the bottom one first.
        return global.get_window_actors()
            .map(actor => actor.get_meta_window())
            .filter(window => window !== null)
            .map(window => describe(window, activeWorkspace));
    }

    GetPointer() {
        const [x, y] = global.get_pointer();
        return [x, y];
    }
}

export default class LindaExtension extends Extension {
    enable() {
        this._service = Gio.DBusExportedObject.wrapJSObject(INTERFACE, new LindaService(this.metadata.version));
        this._service.export(Gio.DBus.session, OBJECT_PATH);
    }

    disable() {
        this._service?.unexport();
        this._service = null;
    }
}
