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
// WatchPointer has PointerMoved, x and y as GetPointer's, sent to the caller alone each time the pointer
// moves, at most every MOVE_INTERVAL_MS, the last place always, until it calls UnwatchPointer or leaves
// the bus. GetPointerColor answers where the pointer is and the red, green and blue of the pixel under
// it, which audio coordinates sound as brightness: of that pixel alone, so that no program can read the
// screen through it. Ready, from version 3, is sent to all as the extension is enabled, which GNOME
// Shell does anew each time the screen is unlocked, so that a watcher asks for the moves again.
//
// Nothing here moves the pointer, reads what is typed, or keeps anything: it only answers questions.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const OBJECT_PATH = '/org/gnome/Shell/Extensions/Linda';
// Milliseconds at least between two PointerMoved, as Linda hands moves on.
const MOVE_INTERVAL_MS = 50;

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
    <method name="WatchPointer"/>
    <method name="UnwatchPointer"/>
    <signal name="PointerMoved">
      <arg type="i" name="x"/>
      <arg type="i" name="y"/>
    </signal>
    <method name="GetPointerColor">
      <arg type="i" direction="out" name="x"/>
      <arg type="i" direction="out" name="y"/>
      <arg type="y" direction="out" name="red"/>
      <arg type="y" direction="out" name="green"/>
      <arg type="y" direction="out" name="blue"/>
    </method>
    <signal name="Ready"/>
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

function cursorTracker() {
    // GNOME Shell 46 and later give it from the backend, 45 from the display.
    return global.backend?.get_cursor_tracker?.() ?? Meta.CursorTracker.get_for_display(global.display);
}

// The color pick_color_finish gives, which GJS hands back alone or in an array with its result.
function pickedColor(result) {
    if (Array.isArray(result))
        return result.find(value => value !== null && typeof value === 'object');
    return result;
}

class LindaService {
    constructor(connection, version) {
        this._connection = connection;
        this._version = version;
        // The unique bus name of each watcher, with the id of the watch on it leaving the bus.
        this._watchers = new Map();
        this._tracker = null;
        this._trackerId = 0;
        this._timeoutId = 0;
        this._lastSent = 0;
        this._sentPlace = null;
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

    WatchPointerAsync(params, invocation) {
        const sender = invocation.get_sender();
        if (sender && !this._watchers.has(sender)) {
            const id = Gio.bus_watch_name_on_connection(
                this._connection, sender, Gio.BusNameWatcherFlags.NONE, null,
                () => this._unwatch(sender));
            this._watchers.set(sender, id);
            this._startTracking();
        }
        invocation.return_value(null);
    }

    UnwatchPointerAsync(params, invocation) {
        this._unwatch(invocation.get_sender());
        invocation.return_value(null);
    }

    GetPointerColorAsync(params, invocation) {
        const [x, y] = global.get_pointer();
        const screenshot = new Shell.Screenshot();
        screenshot.pick_color(x, y, (object, result) => {
            try {
                const color = pickedColor(object.pick_color_finish(result));
                invocation.return_value(new GLib.Variant(
                    '(iiyyy)', [x, y, color.red, color.green, color.blue]));
            } catch (e) {
                invocation.return_error_literal(Gio.IOErrorEnum, Gio.IOErrorEnum.FAILED, `${e}`);
            }
        });
    }

    _unwatch(sender) {
        const id = this._watchers.get(sender);
        if (id === undefined)
            return;
        Gio.bus_unwatch_name(id);
        this._watchers.delete(sender);
        if (this._watchers.size === 0)
            this._stopTracking();
    }

    _startTracking() {
        if (this._tracker)
            return;
        this._tracker = cursorTracker();
        this._trackerId = this._tracker.connect('position-invalidated', () => this._moved());
    }

    _stopTracking() {
        if (this._tracker) {
            this._tracker.disconnect(this._trackerId);
            this._tracker = null;
            this._trackerId = 0;
        }
        if (this._timeoutId) {
            GLib.source_remove(this._timeoutId);
            this._timeoutId = 0;
        }
        this._sentPlace = null;
    }

    _moved() {
        if (this._timeoutId)
            return;
        const wait = this._lastSent + MOVE_INTERVAL_MS - GLib.get_monotonic_time() / 1000;
        if (wait <= 0) {
            this._send();
            return;
        }
        this._timeoutId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, Math.ceil(wait), () => {
            this._timeoutId = 0;
            this._send();
            return GLib.SOURCE_REMOVE;
        });
    }

    _send() {
        const [x, y] = global.get_pointer();
        if (this._sentPlace && this._sentPlace[0] === x && this._sentPlace[1] === y)
            return;
        this._sentPlace = [x, y];
        this._lastSent = GLib.get_monotonic_time() / 1000;
        const place = new GLib.Variant('(ii)', [x, y]);
        for (const sender of this._watchers.keys()) {
            try {
                this._connection.emit_signal(
                    sender, OBJECT_PATH, 'org.gnome.Shell.Extensions.Linda', 'PointerMoved', place);
            } catch (e) {
                logError(e, 'Linda: sending the pointer\'s place');
            }
        }
    }

    destroy() {
        for (const sender of [...this._watchers.keys()])
            this._unwatch(sender);
    }
}

export default class LindaExtension extends Extension {
    enable() {
        this._implementation = new LindaService(Gio.DBus.session, this.metadata.version);
        this._service = Gio.DBusExportedObject.wrapJSObject(INTERFACE, this._implementation);
        this._service.export(Gio.DBus.session, OBJECT_PATH);
        // GNOME Shell disables extensions while the screen is locked and enables them anew as it is
        // unlocked, knowing of no watcher then: Linda asks again as it hears this.
        try {
            Gio.DBus.session.emit_signal(
                null, OBJECT_PATH, 'org.gnome.Shell.Extensions.Linda', 'Ready', null);
        } catch (e) {
            logError(e, 'Linda: saying the extension is ready');
        }
    }

    disable() {
        this._service?.unexport();
        this._service = null;
        this._implementation?.destroy();
        this._implementation = null;
    }
}
