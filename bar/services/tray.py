"""The tray's registry (org.kde.StatusNotifierWatcher): apps announce their tray icons here, tray_island.py lists them.

The bus gives the name to one program. While another desktop shell has it we queue, note what is registered there,
and carry that list on when it leaves, because not every app announces itself a second time.
"""
from gi.repository import Gio, GLib

NAME, PATH = 'org.kde.StatusNotifierWatcher', '/StatusNotifierWatcher'
XML = '''<node><interface name="org.kde.StatusNotifierWatcher">
<method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
<method name="RegisterStatusNotifierHost"><arg type="s" direction="in"/></method>
<property name="RegisteredStatusNotifierItems" type="as" access="read"/>
<property name="IsStatusNotifierHostRegistered" type="b" access="read"/>
<property name="ProtocolVersion" type="i" access="read"/>
<signal name="StatusNotifierItemRegistered"><arg type="s"/></signal>
<signal name="StatusNotifierItemUnregistered"><arg type="s"/></signal>
<signal name="StatusNotifierHostRegistered"/>
</interface></node>'''


class Service:
    def __init__(self, host):
        self.items = {}                       # "bus/path" -> unique name of its owner
        self.active = False
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.bus.register_object(PATH, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], self.call, self.get, None)
        self.bus.signal_subscribe('org.freedesktop.DBus', 'org.freedesktop.DBus', 'NameOwnerChanged', '/org/freedesktop/DBus',
                                  None, Gio.DBusSignalFlags.NONE, self.owner_changed)
        for member in ('StatusNotifierItemRegistered', 'StatusNotifierItemUnregistered'):
            self.bus.signal_subscribe(None, NAME, member, PATH, None, Gio.DBusSignalFlags.NONE, lambda *_: self.watch())
        Gio.bus_own_name_on_connection(self.bus, NAME, Gio.BusNameOwnerFlags.NONE, self.acquired, self.lost)

    # --- while somebody else has the name
    def watch(self):
        if self.active:
            return
        self.bus.call(NAME, PATH, 'org.freedesktop.DBus.Properties', 'Get',
                      GLib.Variant('(ss)', (NAME, 'RegisteredStatusNotifierItems')), GLib.VariantType('(v)'),
                      Gio.DBusCallFlags.NO_AUTO_START, 2000, None, self.watched)

    def watched(self, bus, result):
        try:
            entries = bus.call_finish(result).unpack()[0]
        except GLib.Error:
            return
        if not self.active:
            self.items = {str(e): None for e in entries}

    def lost(self, *_):
        self.active = False
        self.watch()

    def acquired(self, *_):
        self.active = True
        old, self.items = self.items, {}
        for entry in old:
            self.add(entry)
        self.emit('StatusNotifierHostRegistered', None)

    # --- while we have it
    def owner_of(self, name):
        try:
            return self.bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'GetNameOwner',
                                      GLib.Variant('(s)', (name,)), None, Gio.DBusCallFlags.NONE, 500, None).unpack()[0]
        except GLib.Error:
            return None

    def add(self, entry):
        owner = self.owner_of(entry.split('/', 1)[0])
        if owner is None:
            return
        path = entry[entry.index('/'):]
        # one icon can announce itself by its unique name and by a well-known one: keep one of them
        if entry not in self.items and not any(o == owner and e[e.index('/'):] == path for e, o in self.items.items()):
            self.items[entry] = owner
            self.emit('StatusNotifierItemRegistered', GLib.Variant('(s)', (entry,)))

    def owner_changed(self, _bus, _sender, _path, _iface, _signal, params):
        name, _old, new = params.unpack()
        if self.active and not new:
            for entry in [e for e, owner in self.items.items() if name in (owner, e.split('/', 1)[0])]:
                del self.items[entry]
                self.emit('StatusNotifierItemUnregistered', GLib.Variant('(s)', (entry,)))

    def emit(self, signal, args):
        try:
            self.bus.emit_signal(None, PATH, NAME, signal, args)
            if args is not None:
                changed = GLib.Variant('(sa{sv}as)', (NAME, {'RegisteredStatusNotifierItems': GLib.Variant('as', list(self.items))}, []))
                self.bus.emit_signal(None, PATH, 'org.freedesktop.DBus.Properties', 'PropertiesChanged', changed)
        except GLib.Error:
            pass

    def call(self, _bus, sender, _path, _iface, method, params, invocation):
        service = params.unpack()[0]
        invocation.return_value(None)
        if method == 'RegisterStatusNotifierItem':
            # either a bus name (the icon is at the usual path) or just a path on the caller's connection
            self.add(sender + service if service.startswith('/') else service + '/StatusNotifierItem')

    def get(self, _bus, _sender, _path, _iface, prop):
        return {'RegisteredStatusNotifierItems': GLib.Variant('as', list(self.items)),
                'IsStatusNotifierHostRegistered': GLib.Variant('b', True), 'ProtocolVersion': GLib.Variant('i', 0)}[prop]

    def tick(self, now, alone):
        pass

    def state(self):
        return dict(active=self.active, items=len(self.items))
