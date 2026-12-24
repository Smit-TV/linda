// Linda screen reader support for GNOME Shell: what Linda needs to know from GNOME Shell itself.
//
// service.js answers it on the session bus and says what each answer holds; access.js says to whom.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

import {LindaService} from './service.js';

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

const shell = {
    windows() {
        const activeWorkspace = global.workspace_manager.get_active_workspace();
        // The window actors are in stacking order, the bottom one first.
        return global.get_window_actors()
            .map(actor => actor.get_meta_window())
            .filter(window => window !== null)
            .map(window => describe(window, activeWorkspace));
    },

    pointer() {
        const [x, y] = global.get_pointer();
        return [x, y];
    },

    color(x, y, done) {
        new Shell.Screenshot().pick_color(x, y, (screenshot, result) => {
            let color = null;
            try {
                color = pickedColor(screenshot.pick_color_finish(result));
            } catch (e) {
                done(null, e);
                return;
            }
            done([color.red, color.green, color.blue], null);
        });
    },

    watchPointer(moved) {
        const tracker = cursorTracker();
        const id = tracker.connect('position-invalidated', moved);
        return () => tracker.disconnect(id);
    },
};

function systemBus() {
    try {
        return Gio.DBus.system;
    } catch (e) {
        // Without it linda-keyd cannot be asked, and nobody gets access.
        return null;
    }
}

export default class LindaExtension extends Extension {
    enable() {
        this._service = new LindaService(Gio.DBus.session, systemBus(), shell, this.metadata.version);
    }

    // Called as the screen is locked too, as metadata.json asks for no session mode but the user's.
    disable() {
        this._service?.destroy();
        this._service = null;
    }
}
