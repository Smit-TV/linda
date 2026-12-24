// What the extension answers on the session bus, and to whom.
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
// Everything but Version needs access, which a caller gets as access.js says, with RequestAccess and
// CompleteAccess; without it each call is refused with the error AccessDenied, and no PointerMoved comes.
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
// This file needs nothing of GNOME Shell's: extension.js hands it a shell with windows(), pointer(),
// color(x, y, done) and watchPointer(moved), which answers a function that ends the watch.
//
// Nothing here moves the pointer, reads what is typed, or keeps anything: it only answers questions.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import {ACCESS_DENIED, AccessGate} from './access.js';

export const OBJECT_PATH = '/org/gnome/Shell/Extensions/Linda';
const INTERFACE_NAME = 'org.gnome.Shell.Extensions.Linda';
// Milliseconds at least between two PointerMoved, as Linda hands moves on.
const MOVE_INTERVAL_MS = 50;

const INTERFACE = `
<node>
  <interface name="org.gnome.Shell.Extensions.Linda">
    <method name="RequestAccess">
      <arg type="ay" direction="out" name="value"/>
    </method>
    <method name="CompleteAccess">
      <arg type="b" direction="out" name="granted"/>
    </method>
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

function deny(invocation) {
    invocation.return_dbus_error(ACCESS_DENIED, 'Only the program linda-keyd is capturing for has access');
}

export class LindaService {
    constructor(sessionBus, systemBus, shell, version) {
        this._connection = sessionBus;
        this._shell = shell;
        this._version = version;
        this._gate = new AccessGate(sessionBus, systemBus, caller => this._unwatch(caller));
        // The unique bus names that have asked for PointerMoved, each with access.
        this._watchers = new Set();
        this._stopWatching = null;
        this._timeoutId = 0;
        this._lastSent = 0;
        this._sentPlace = null;
        this._exported = Gio.DBusExportedObject.wrapJSObject(INTERFACE, this);
        this._exported.export(sessionBus, OBJECT_PATH);
        // GNOME Shell disables extensions while the screen is locked and enables them anew as it is
        // unlocked, knowing of no watcher then: Linda asks again as it hears this.
        sessionBus.emit_signal(null, OBJECT_PATH, INTERFACE_NAME, 'Ready', null);
    }

    // The version of the interface, which Linda asks to know what it may call. It is the extension's
    // own version in metadata.json, so that the two are always changed together.
    get Version() {
        return this._version;
    }

    RequestAccessAsync(_params, invocation) {
        const value = this._gate.request(invocation.get_sender());
        if (value)
            invocation.return_value(new GLib.Variant('(ay)', [value]));
        else
            deny(invocation);
    }

    CompleteAccessAsync(_params, invocation) {
        this._gate.complete(invocation.get_sender(), granted =>
            invocation.return_value(new GLib.Variant('(b)', [granted])));
    }

    GetWindowsAsync(_params, invocation) {
        this._answer(invocation, () => new GLib.Variant('(aa{sv})', [this._shell.windows()]));
    }

    GetPointerAsync(_params, invocation) {
        this._answer(invocation, () => new GLib.Variant('(ii)', this._shell.pointer()));
    }

    WatchPointerAsync(_params, invocation) {
        this._answer(invocation, caller => {
            this._watchers.add(caller);
            this._stopWatching ??= this._shell.watchPointer(() => this._moved());
            return null;
        });
    }

    UnwatchPointerAsync(_params, invocation) {
        this._answer(invocation, caller => {
            this._unwatch(caller);
            return null;
        });
    }

    GetPointerColorAsync(_params, invocation) {
        const caller = invocation.get_sender();
        const grant = this._gate.grant(caller);
        if (!grant) {
            deny(invocation);
            return;
        }
        const [x, y] = this._shell.pointer();
        this._shell.color(x, y, (color, error) => {
            // Withdrawn while the pixel was read, even if granted anew since.
            if (this._gate.grant(caller) !== grant)
                deny(invocation);
            else if (error)
                invocation.return_error_literal(Gio.IOErrorEnum, Gio.IOErrorEnum.FAILED, `${error}`);
            else
                invocation.return_value(new GLib.Variant('(iiyyy)', [x, y, ...color]));
        });
    }

    // The one way anything is answered at once: only to a caller with access.
    _answer(invocation, values) {
        const caller = invocation.get_sender();
        if (!this._gate.grant(caller)) {
            deny(invocation);
            return;
        }
        try {
            invocation.return_value(values(caller));
        } catch (e) {
            invocation.return_error_literal(Gio.IOErrorEnum, Gio.IOErrorEnum.FAILED, `${e}`);
        }
    }

    _unwatch(caller) {
        if (!this._watchers.delete(caller) || this._watchers.size > 0)
            return;
        this._stopWatching?.();
        this._stopWatching = null;
        if (this._timeoutId)
            GLib.source_remove(this._timeoutId);
        this._timeoutId = 0;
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
        const [x, y] = this._shell.pointer();
        if (this._sentPlace && this._sentPlace[0] === x && this._sentPlace[1] === y)
            return;
        this._sentPlace = [x, y];
        this._lastSent = GLib.get_monotonic_time() / 1000;
        const place = new GLib.Variant('(ii)', [x, y]);
        for (const sender of this._watchers) {
            try {
                this._connection.emit_signal(
                    sender, OBJECT_PATH, INTERFACE_NAME, 'PointerMoved', place);
            } catch (e) {
                logError(e, 'Linda: sending the pointer\'s place');
            }
        }
    }

    destroy() {
        // Ends every grant, and with them every watch on the pointer.
        this._gate.destroy();
        this._exported.unexport();
    }
}
