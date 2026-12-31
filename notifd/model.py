"""Notification data model + persistent history."""
import json
import os
import time
from pathlib import Path

STATE_DIR = Path.home() / '.local/state/notifd'
HISTORY = STATE_DIR / 'history.json'
STATE_FILE = STATE_DIR / 'state.json'
SETTINGS_FILE = Path.home() / '.config/archipel/settings.json'

LOW, NORMAL, CRITICAL = 0, 1, 2
_prefs_cache = {'mt': None, 'data': {}}


def notif_prefs():
    """Read optional `notifications` settings from ~/.config/archipel/settings.json (cached by mtime)."""
    try:
        mt = SETTINGS_FILE.stat().st_mtime_ns
    except OSError:
        return {}
    if mt != _prefs_cache['mt']:
        try:
            d = json.loads(SETTINGS_FILE.read_text()).get('notifications')
            _prefs_cache.update(mt=mt, data=d if isinstance(d, dict) else {})
        except (OSError, ValueError, AttributeError):
            _prefs_cache.update(mt=mt, data={})
    return _prefs_cache['data']


def is_app_muted(app, desktop=''):
    muted = notif_prefs().get('muted_apps') or []
    app_low = ((app or '') + ' ' + (desktop or '')).strip().lower()
    if not app_low:
        return False
    return any(isinstance(m, str) and m.strip() and m.strip().lower() in app_low for m in muted)


def toggle_muted_app(app_name):
    """Toggle `app_name` in notifications.muted_apps inside settings.json. Returns True if now muted."""
    key = (app_name or '').strip()
    if not key:
        return False
    try:
        data = json.loads(SETTINGS_FILE.read_text()) if SETTINGS_FILE.is_file() else {}
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    noti = data.get('notifications')
    if not isinstance(noti, dict):
        noti = {}
    cur = [str(x).strip() for x in (noti.get('muted_apps') or []) if isinstance(x, str) and x.strip()]
    low = key.lower()
    kept = [x for x in cur if x.lower() != low and x.lower() not in low]
    now_muted = len(kept) == len(cur)
    if now_muted:
        kept.append(key)
    noti['muted_apps'] = kept
    data['notifications'] = noti
    try:
        write_json(SETTINGS_FILE, data)
        _prefs_cache['mt'] = None
    except OSError:
        pass
    return now_muted


class Notif:
    __slots__ = ('id', 'app', 'summary', 'body', 'icon', 'image', 'actions', 'urgency',
                 'timeout', 'ts', 'category', 'resident', 'transient', 'desktop')

    def __init__(self, id, app, summary, body, icon, actions, urgency, timeout, category='',
                 resident=False, transient=False, image=None, ts=None, desktop=''):
        self.id = id
        self.app = app or ''
        self.summary = summary or ''
        self.body = body or ''
        self.icon = icon or ''
        self.image = image            # GdkPixbuf or None (never persisted)
        self.actions = actions        # [(key, label)]
        self.urgency = urgency
        self.timeout = timeout        # ms: -1 default, 0 never
        self.ts = ts or time.time()
        self.category = category
        self.resident = resident
        self.transient = transient
        self.desktop = desktop or ''

    def to_json(self):
        return dict(id=self.id, app=self.app, summary=self.summary, body=self.body, icon=self.icon,
                    urgency=self.urgency, ts=self.ts, category=self.category, desktop=self.desktop)

    @classmethod
    def from_json(cls, d):
        return cls(d.get('id', 0), d.get('app', ''), d.get('summary', ''), d.get('body', ''), d.get('icon', ''),
                   [], d.get('urgency', NORMAL), -1, d.get('category', ''), ts=d.get('ts'),
                   desktop=d.get('desktop', ''))

    def seconds(self):
        """How long the toast stays: None = sticky."""
        p = notif_prefs()
        if self.timeout == 0:
            return None
        if self.urgency == CRITICAL and self.timeout < 0:
            ct = p.get('timeout_critical', 0)
            return float(ct) if isinstance(ct, (int, float)) and ct > 0 else None
        if self.timeout > 0:
            return max(2.0, self.timeout / 1000.0)
        if self.urgency == LOW:
            lt = p.get('timeout_low', 4.5)
            return max(1.5, float(lt)) if isinstance(lt, (int, float)) else 4.5
        nt = p.get('timeout_normal', 7.0)
        return max(1.5, float(nt)) if isinstance(nt, (int, float)) else 7.0


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False))
    os.replace(tmp, path)


def history_limit():
    lim = notif_prefs().get('history_limit', 150)
    return max(20, min(500, int(lim))) if isinstance(lim, (int, float)) else 150


def load_history(limit=None):
    lim = history_limit() if limit is None else limit
    try:
        data = json.loads(HISTORY.read_text())
    except (OSError, ValueError):
        return []
    return [Notif.from_json(d) for d in data[-lim:]]


def save_history(items):
    lim = history_limit()
    try:
        write_json(HISTORY, [n.to_json() for n in items[-lim:]])
    except OSError:
        pass
