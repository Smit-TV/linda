// Who may ask the extension anything: only the program linda-keyd is capturing the keyboard for.
//
// Any program can call GNOME Shell on the session bus, and nothing in a call says which program sent it.
// So a caller first proves that it is linda-keyd's client:
//
//   1. RequestAccess answers 16 random bytes, for that caller's unique bus name alone, usable once and
//      only for a few seconds.
//   2. The caller sends them to linda-keyd over the connection it has the keys from.
//   3. CompleteAccess has linda-keyd asked, on the system bus, whether its client sent them. Only a yes
//      grants access, and only to that unique name, which no other program can have later.
//
// linda-keyd does not verify that its client is Linda. A yes means that the caller already reads every
// key typed, which is more than anything answered here.
//
// Every grant ends as linda-keyd stops capturing or leaves the bus, and its holder's as the holder leaves
// the bus. GNOME Shell disables the extension while the screen is locked, which ends them all. None comes
// back by itself. Whatever fails or takes too long is a no.
//
// This file needs nothing of GNOME Shell's, so that the tests run it as it is.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const KEYD_NAME = 'io.github.mudb0y.linda.keyd';
const KEYD_PATH = '/io/github/mudb0y/linda/keyd';
const KEYD_INTERFACE = 'io.github.mudb0y.linda.keyd.Access';
const VALUE_BYTES = 16;
const VALUE_LIFETIME_US = 5 * 1000 * 1000;
// Callers waiting at once. A person has one screen reader.
const REQUESTS_MAX = 16;
// Less than Linda waits for its answer.
const KEYD_TIMEOUT_MS = 400;
export const ACCESS_DENIED = 'org.gnome.Shell.Extensions.Linda.Error.AccessDenied';

// GLib's own random numbers can be foretold from earlier ones; the kernel's cannot.
function randomBytes(count) {
    const stream = Gio.File.new_for_path('/dev/urandom').read(null);
    try {
        const bytes = stream.read_bytes(count, null).toArray();
        if (bytes.length !== count)
            throw new Error('too few random bytes');
        return bytes;
    } finally {
        stream.close(null);
    }
}

export class AccessGate {
    // withdrawn is called with the unique name of each caller that loses its access.
    constructor(sessionBus, systemBus, withdrawn) {
        this._sessionBus = sessionBus;
        this._systemBus = systemBus;
        this._withdrawn = withdrawn;
        // By unique bus name: the value given out, and the grant, an object of its own each time.
        this._requests = new Map();
        this._grants = new Map();
        // The watch on each of those names leaving the bus.
        this._watches = new Map();
        // Changes with everything that ends all access, so that a yes on its way then counts for nothing.
        this._period = 0;
        this._keyd = null;
        this._released = 0;
        this._keydWatch = systemBus ? Gio.bus_watch_name_on_connection(
            systemBus, KEYD_NAME, Gio.BusNameWatcherFlags.NONE,
            (_bus, _name, owner) => this._keydCame(owner),
            () => this._keydWent()) : 0;
    }

    request(caller) {
        this._forgetExpired();
        if (!caller || !this._keyd || (!this._requests.has(caller) && this._requests.size >= REQUESTS_MAX))
            return null;
        const value = randomBytes(VALUE_BYTES);
        this._requests.set(caller, {value, expires: GLib.get_monotonic_time() + VALUE_LIFETIME_US});
        this._watch(caller);
        return value;
    }

    // Calls done with whether the caller has access now.
    complete(caller, done) {
        this._forgetExpired();
        const request = this._requests.get(caller);
        // Used up whatever the answer.
        this._requests.delete(caller);
        if (!request || !this._keyd) {
            this._unwatchUnused(caller);
            done(false);
            return;
        }
        const period = this._period;
        // Released is subscribed to since linda-keyd came, on this same connection, and by its owner's
        // unique name, so one sent after a yes is always heard, and after it.
        this._systemBus.call(
            this._keyd, KEYD_PATH, KEYD_INTERFACE, 'Confirmed',
            new GLib.Variant('(ay)', [request.value]), new GLib.VariantType('(b)'),
            Gio.DBusCallFlags.NO_AUTO_START, KEYD_TIMEOUT_MS, null,
            (bus, result) => {
                let confirmed = false;
                try {
                    [confirmed] = bus.call_finish(result).deepUnpack();
                } catch (e) {
                    // No answer is a no.
                }
                // The caller may have left meanwhile, and its watch with it.
                const granted = confirmed && period === this._period && this._watches.has(caller);
                if (granted)
                    this._grants.set(caller, {});
                else
                    this._unwatchUnused(caller);
                done(granted);
            });
    }

    // The caller's grant, or undefined. For an answer that comes later, the same must still be there then:
    // one withdrawn and granted anew meanwhile is another.
    grant(caller) {
        return this._grants.get(caller);
    }

    destroy() {
        this._endAll();
        if (this._keydWatch)
            Gio.bus_unwatch_name(this._keydWatch);
        this._keydWatch = 0;
        this._unsubscribe();
        this._keyd = null;
    }

    _keydCame(owner) {
        this._keydWent();
        this._keyd = owner;
        this._released = this._systemBus.signal_subscribe(
            owner, KEYD_INTERFACE, 'Released', KEYD_PATH, null, Gio.DBusSignalFlags.NONE,
            () => this._endAll());
    }

    _keydWent() {
        this._keyd = null;
        this._unsubscribe();
        this._endAll();
    }

    _unsubscribe() {
        if (this._released)
            this._systemBus.signal_unsubscribe(this._released);
        this._released = 0;
    }

    _endAll() {
        this._period++;
        for (const caller of [...this._watches.keys()])
            this._end(caller);
    }

    _end(caller) {
        const had = this._grants.delete(caller);
        this._requests.delete(caller);
        this._unwatchUnused(caller);
        if (had)
            this._withdrawn(caller);
    }

    _forgetExpired() {
        const now = GLib.get_monotonic_time();
        for (const [caller, {expires}] of [...this._requests]) {
            if (now >= expires) {
                this._requests.delete(caller);
                this._unwatchUnused(caller);
            }
        }
    }

    _watch(caller) {
        if (!this._watches.has(caller)) {
            this._watches.set(caller, Gio.bus_watch_name_on_connection(
                this._sessionBus, caller, Gio.BusNameWatcherFlags.NONE, null, () => this._end(caller)));
        }
    }

    _unwatchUnused(caller) {
        const watch = this._watches.get(caller);
        if (watch === undefined || this._requests.has(caller) || this._grants.has(caller))
            return;
        this._watches.delete(caller);
        Gio.bus_unwatch_name(watch);
    }
}
