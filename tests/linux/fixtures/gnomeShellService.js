// The GNOME Shell extension's own access.js and service.js, on the session bus as GNOME Shell's name, with
// a pretend shell behind them. usage: gjs -m gnomeShellService.js EXTENSION_DIR
// Do(s) on /test has it act: "move X Y", "color" (the pixel asked for is read), "lock" and "unlock" (GNOME
// Shell disables the extension, and enables it anew).

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const [directory] = ARGV;
const {LindaService} = await import(`file://${directory}/service.js`);
const loop = new GLib.MainLoop(null, false);
let place = [10, 20];
let moved = null;
let reads = [];
let service = null;

const shell = {
    windows: () => [{
        id: new GLib.Variant('t', 1), pid: new GLib.Variant('i', 2), title: new GLib.Variant('s', 'Secret'),
        frame: new GLib.Variant('(iiii)', [0, 0, 100, 100]),
    }],
    pointer: () => place,
    color: (x, y, done) => reads.push(done),
    watchPointer: callback => {
        moved = callback;
        return () => (moved = null);
    },
};

function enable() {
    service = new LindaService(Gio.DBus.session, Gio.DBus.system, shell, 4);
}

const control = Gio.DBusExportedObject.wrapJSObject(
    `<node><interface name="org.linda.Test">
       <method name="Do"><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
     </interface></node>`,
    {
        Do(line) {
            const [what, ...rest] = line.split(' ');
            if (what === 'move') {
                place = rest.map(Number);
                moved?.();
            } else if (what === 'color') {
                reads.splice(0).forEach(done => done([1, 2, 3], null));
            } else if (what === 'lock') {
                service.destroy();
                service = null;
            } else if (what === 'unlock') {
                enable();
            } else if (what === 'state') {
                return JSON.stringify({watching: moved !== null, reads: reads.length});
            }
            return '';
        },
    });
control.export(Gio.DBus.session, '/test');
enable();
Gio.bus_own_name_on_connection(
    Gio.DBus.session, 'org.gnome.Shell', Gio.BusNameOwnerFlags.NONE, () => print('ready'), () => loop.quit());
await loop.runAsync();
