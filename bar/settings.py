"""Where the options come from, weakest first:

  1. the defaults here and in each component's plugin.toml
  2. ~/.config/archipel/settings.json, which the settings app writes
  3. ~/.config/archipel/config.toml, written by hand; what stands there always wins
"""
import json
import os
import re
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path.home()
sys.path.append(str(HERE.parent / 'islands/kit'))
import material  # noqa: E402

STATE = Path((os.environ.get('XDG_STATE_HOME') or str(HOME / '.local/state')))
HOUSE = HOME / '.config/archipel'
CONFIG = Path(os.environ.get('ARCHIPEL_CONFIG', str(HOUSE / 'config.toml')))
STORE = HOUSE / 'settings.json'
PALETTE = HOUSE / 'palette.json'
STYLE = STATE / 'desk-style/style.json'                    # what the islands are made of


def tone(choice, part='bar'):
    """What the pieces of the bar (or switch) are made of: light or dark glass, solid black or white, or material."""
    style = material.style_of(part)
    if style == 'material':
        return 'material'
    if style == 'black':
        return 'white' if choice == 'light' else 'black'
    return choice


BAR = dict(thickness=34, padding=14, edge_padding=-1, spacing=6, capsule=True, capsule_padding=6.0, capsule_thickness=.76,
           capsule_opacity=.5, radius=15, face='capsules', base='glass', smoke=.3, ground=1.0, ghost=True, lights=False, tone='auto', middle='icons', opens='touch', wheel='', font='', heavy=True, round=17, room=100, apart=20, size=100, air=-1, background_opacity=0.0, reserve_space=True, layer='top',
           scroll_up=['niri', 'msg', 'action', 'focus-column-left'],
           scroll_down=['niri', 'msg', 'action', 'focus-column-right'])
# face "words": only text and signs (components/words.py). What they lie on is `base`: "glass", a floating pane (pane.py; smoke: how
# dark), or "strip", a dark strip from edge to edge that reaches down to the windows (ground: how opaque, 0: only the wallpaper)
WORDS = dict(capsule=False, spacing=30, padding=22, bg='#07050d')
# face "stickers": drawings with a thick edge right on the wallpaper (components/stickers.py). ghost: it brings the next song;
# lights: coloured light behind them all the time, not only when something happens
STICKERS = dict(capsule=False, spacing=24, padding=16, background_opacity=0.0)
# size: how large the looks that the bar draws itself are, in percent; air: free space above and below, in px (-1: half the gap
# between windows, so that it is the same above and below)
# face "fused": three pieces of glass (fused.py, components/fused.py). tone: light, dark, or auto: like the system
# font: '' is the usual one; heavy: thick letters; round: the corners, in px; room: glass beyond what stands on it, in percent; apart:
# between two parts, in px; opens: does the stack open at a touch or at a click
# wheel: what the wheel does where nothing stands: volume, brightness, windows, spaces, none ('': scroll_up, scroll_down)
# middle: what stands in the middle of them: icons, the open programs; deck, the workspaces as a stack of glass (deck.py)
FUSED = dict(capsule=False, spacing=20, padding=27, background_opacity=0.0)
COLORS = dict(accent='#3584e4', text='#ffffff', surface='#000000', bg='#000000', error='#ff5c61')
# parts that are described instead of programmed, the way users can make their own (see README)
PRESETS = dict(
    apps=dict(title='启动器', icon='view-app-grid-symbolic', click='archipel launch', tooltip='搜应用、文件、窗口、设置'),
    power=dict(title='电源', icon='system-shutdown-symbolic', click='menu:power', tooltip='锁屏、睡眠、注销、重启、关机'),
    awake=dict(title='防休眠', icon='☕', state='awake', click='archipel awake toggle', tooltip='打开后不会自动关屏、锁屏和睡眠'),
    pick=dict(title='取色', icon='color-select-symbolic', click='archipel pick', tooltip='取屏幕上的颜色并复制'),
    shot=dict(title='截图', icon='camera-photo-symbolic', click='archipel-screenshot', right='archipel record', tooltip='截图、标注 · 右键：录整个屏幕，再点一次结束'),
    settings=dict(title='设置', icon='preferences-system-symbolic', click='archipel settings', right='archipel arrange', tooltip='桌面设置 · 右键：排列组件'),
)
LAYOUT = dict(start=['clock', 'agenda', 'media'], center=['ruler'], end=['tray', 'bell', 'status', 'battery', 'grok'])


def read_toml(path):
    try:
        return tomllib.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def read_json(path):
    try:
        v = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


def stamp(paths):
    out = []
    for p in paths:
        try:
            out.append(os.stat(p).st_mtime_ns)
        except OSError:
            out.append(0)
    return out


def gap():
    """The space niri leaves round the windows: the strip fills it, so that nothing of the wallpaper shows in between."""
    v = read_json(HOUSE / 'niri-appearance.json').get('gaps')
    if not isinstance(v, (int, float)):
        v = 0
        for name in ('config.kdl', 'desk-appearance.kdl'):
            try:
                found = re.findall(r'^\s*gaps\s+([\d.]+)', (HOME / '.config/niri' / name).read_text(), re.M)
                v = float(found[-1]) if found else v
            except OSError:
                pass
    return max(0, min(24, round(v)))


def table(value):
    return value if isinstance(value, dict) else {}


class Settings:
    def __init__(self):
        self.error = ''
        self.mine, self.store = {}, {}
        self.stamp = None
        self.defaults = {}
        self.load()

    def paths(self):
        return [CONFIG, STORE, PALETTE]

    def changed(self):
        return stamp(self.paths()) != self.stamp or material.look('bar') != self.look or stamp([STYLE]) != self.styled

    def load(self):
        self.stamp, self.look, self.styled = stamp(self.paths()), material.look('bar'), stamp([STYLE])
        mine = read_toml(CONFIG) if CONFIG.exists() else {}
        if mine is None:
            self.error = 'config.toml 有语法错误，继续用上一次的设置'       # a typo must not take the bar away
        else:
            self.mine, self.error = mine, ''
        if STORE.exists():
            store = read_json(STORE)
            if store:                                           # empty: caught it half-written, keep the old one
                self.store = store
        self.bar = dict(BAR)
        self.bar.update({k: v for k, v in table(table(self.store.get('bar')).get('default')).items() if k in BAR})
        own = table(self.mine.get('bar'))
        face = own.get('face', self.bar['face'])
        words = face == 'words'
        if face in ('stickers', 'fused'):
            self.bar.update(STICKERS if face == 'stickers' else dict(FUSED, spacing=self.number('apart', 20, 6, 48)))
        if words:                                               # the numbers for the capsules mean nothing here
            self.bar.update({k: v for k, v in WORDS.items() if k in BAR}, background_opacity=own.get('ground', self.bar['ground']))
            if own.get('base', self.bar['base']) == 'glass':
                self.bar.update(padding=28, background_opacity=0.0)
        ep = self.bar.get('edge_padding', -1)
        if face in ('stickers', 'fused', 'words') and isinstance(ep, (int, float)) and ep >= 0:
            self.bar['padding'] = max(0, min(64, int(ep)))
        self.bar.update(own)
        self.drawn, thick = face in ('words', 'stickers', 'fused'), float(self.bar['thickness'])
        self.zoom = max(60.0, min(140.0, float(self.bar['size']))) / 100 if self.drawn else 1.0
        self.bar['size'] = self.zoom * 100
        self.gap = gap() if self.drawn else 0
        air = float(self.bar['air'])
        air = self.gap / 2 if air < 0 else min(16.0, air)
        self.air = air
        self.tall = max(12, round(thick * self.zoom + 2 * air)) if self.drawn else int(thick)          # down to where the windows begin
        self.zone = max(1, self.tall - self.gap)                # niri adds the gap itself
        self.framed = table(self.store.get('frame')).get('enabled') is True      # islands/frame instead of the bar
        theme_cfg = table(self.store.get('theme'))
        shell_mode = 'light' if theme_cfg.get('shell_mode') == 'light' else 'dark'
        raw_tone = own.get('tone', self.bar['tone'])
        if raw_tone in ('light', 'dark'):
            bar_mode = raw_tone
        elif self.look[0] or material.style_of('bar') == 'liquid':
            bar_mode = 'dark' if self.look[1] else 'light'
        else:
            bar_mode = shell_mode
        bar_dark = bar_mode == 'dark'
        self.bar_dark = bar_dark
        raw_island = theme_cfg.get('island_tone', 'auto')
        if raw_island in ('light', 'dark'):
            island_mode = raw_island
        elif raw_island == 'bar':
            island_mode = bar_mode
        else:
            island_mode = shell_mode
        self.island_mode = island_mode
        store_colors = {k: v for k, v in table(self.store.get('colors')).items() if isinstance(v, str) and v.startswith('#') and len(v) == 7}
        plain_base = dict(COLORS, **self.palette(island_mode))
        self.plain = dict(plain_base, **store_colors, **table(self.mine.get('colors')))      # for the islands: a look of the bar is not theirs
        self.colors = dict(COLORS, **self.palette(bar_mode))
        self.colors.update(self.paper(bar_dark, accent=self.colors['accent']))
        if self.look[0]:
            self.bar['capsule_opacity'] = 1.0                   # Material is never see-through
        if words:
            self.colors.update(bg=self.paper(True).get('surface', WORDS['bg']), text='#ffffff')      # light words: always on dark
        elif face == 'stickers':
            self.colors.update(text='#ffffff')
        self.glass = ''
        if face == 'fused':
            self.glass = tone(bar_mode, 'bar')
            if self.glass in ('light', 'white'):
                self.colors.update(text='#17171c', soft='#70717a')
                if self.glass == 'white' and sum(int(self.colors['surface'][i:i + 2], 16) for i in (1, 3, 5)) < 380:
                    self.colors['surface'] = '#ffffff'
            elif self.glass != 'material':
                self.colors.update(text='#f5f6fa', soft='#a5a7b2')
                if self.glass == 'black' and sum(int(self.colors['surface'][i:i + 2], 16) for i in (1, 3, 5)) > 380:
                    self.colors['surface'] = '#000000'
        if 'soft' not in self.colors:
            self.colors['soft'] = '#8a8c96' if bar_dark else '#646670'
        self.colors.update(store_colors)
        self.colors.update(table(self.mine.get('colors')))
        # Window switcher resolves its own independent material style ('switch') + island_mode
        sw_mode = island_mode
        sw_dark = sw_mode == 'dark'
        self.switch_glass = tone(sw_mode, 'switch')
        sw_cols = dict(COLORS, **self.palette(sw_mode))
        if self.switch_glass == 'material':
            _m, _d, own_acc = material.look('switch')
            try:
                c = material.roles(material.from_hex(own_acc or store_colors.get('accent') or sw_cols['accent']), sw_dark)
                sw_cols.update({mine: material.to_hex(c[his]) for mine, his in (('accent', 'primary'), ('text', 'text'), ('surface', 'panel'), ('bg', 'surface'), ('error', 'error'))})
            except ValueError:
                pass
        elif self.switch_glass in ('light', 'white'):
            sw_cols.update(text='#17171c', soft='#70717a')
            if self.switch_glass == 'white' and sum(int(sw_cols['surface'][i:i + 2], 16) for i in (1, 3, 5)) < 380:
                sw_cols['surface'] = '#ffffff'
        else:
            sw_cols.update(text='#f5f6fa', soft='#a5a7b2')
            if self.switch_glass == 'black' and sum(int(sw_cols['surface'][i:i + 2], 16) for i in (1, 3, 5)) > 380:
                sw_cols['surface'] = '#000000'
        sw_cols.update(store_colors)
        sw_cols.update(table(self.mine.get('colors')))
        self.switch_colors = sw_cols

    def table(self, *path):
        """What the settings app and config.toml say together, such as table('component', 'clock')."""
        out = {}
        for src in (self.store, self.mine):
            for k in path:
                src = table(table(src).get(k))
            out.update(src)
        return out

    def number(self, key, usual, low, high):
        try:
            return max(low, min(high, float(self.bar[key])))
        except (TypeError, ValueError):
            return usual

    def palette(self, mode=None):
        """palette.json: {"dark": {"primary": "#…", "on_surface": …}, "light": {…}}, the format of Noctalia's palettes."""
        theme = table(self.store.get('theme'))
        data = read_json(PALETTE)
        mode = mode if mode in ('dark', 'light') else ('light' if theme.get('shell_mode') == 'light' else 'dark')
        p = table(data.get(mode)) or table(data.get('dark'))
        out = {mine: p[his] for mine, his in (('accent', 'primary'), ('text', 'on_surface'), ('surface', 'surface_container'),
                                              ('bg', 'surface')) if isinstance(p.get(his), str)}
        if mode == 'light' and not table(data.get('light')):
            out.update(text='#1c1c20', surface='#ffffff', bg='#ffffff')
        if mode == 'dark' and theme.get('pure_black_dark', True):
            out.update(surface='#000000', bg='#000000')
        return out

    def paper(self, dark=None, accent=None):
        """The Material style colours the bar too, all from one accent."""
        chosen, now, own = self.look
        dark = now if dark is None else dark
        if not chosen:
            return {}
        try:
            c = material.roles(material.from_hex(own or accent or self.colors['accent']), dark)
        except ValueError:                                  # an accent that is not written as #rrggbb
            return {}
        return {mine: material.to_hex(c[his]) for mine, his in (('accent', 'primary'), ('text', 'text'), ('surface', 'panel'), ('bg', 'surface'), ('error', 'error'))}

    def layout(self, output):
        """{'start','center','end'}: lists of component names, for one monitor."""
        out = dict(LAYOUT)
        for src in (table(self.store.get('layout')), table(table(self.store.get('output')).get(output)),
                    table(self.mine.get('layout')), table(table(self.mine.get('output')).get(output))):
            out.update({k: src[k] for k in out if isinstance(src.get(k), list)})
        if not any('record' in names for names in out.values()):          # it only shows itself while something is recorded
            out['end'] = ['record', *out['end']]
        return out

    def save_layout(self, layout):
        """Keep a new order. It goes where the settings app keeps it; config.toml is the user's and is never written."""
        try:
            store = json.loads(STORE.read_text()) if STORE.exists() else {}
        except (OSError, ValueError):
            return
        store['layout'] = layout
        STORE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STORE.with_name('settings.json.tmp')
        tmp.write_text(json.dumps(store, ensure_ascii=False, indent=1))
        os.replace(tmp, STORE)

    def enabled(self, output):
        mine = table(table(self.mine.get('output')).get(output))
        if 'enabled' in mine:
            return bool(mine['enabled'])
        stored = table(table(self.store.get('output')).get(output))
        return bool(stored.get('enabled', True))

    def service_enabled(self, name):
        mine = table(self.mine.get('services'))
        if name in mine:
            return mine[name] is not False
        stored = table(self.store.get('services'))
        return stored.get(name, True) is not False

    def custom(self, name):
        """The description of a component made by the user (or one of ours that is made the same way), or None."""
        out = PRESETS.get(name)
        for src in (self.store, self.mine):
            own = table(src.get('custom')).get(name)
            if isinstance(own, dict):
                out = dict(out or {}, **own)
        return out

    def customs(self):
        return [n for n in dict.fromkeys([*PRESETS, *table(self.store.get('custom')), *table(self.mine.get('custom'))])]

    def options(self, name, plugin_dir=None, plugin_id=None, widget=None):
        if plugin_dir is not None and plugin_dir not in self.defaults:
            data = read_toml(plugin_dir / 'plugin.toml') or {}
            rows = list(data.get('setting') or [])
            for w in data.get('widget') or []:
                rows += w.get('setting') or []
            self.defaults[plugin_dir] = {r['key']: r['default'] for r in rows if 'key' in r and 'default' in r}
        out = dict(self.defaults.get(plugin_dir, {}))
        out.update(table(table(self.store.get('plugin_settings')).get(plugin_id)))
        out.update(table(table(self.store.get('widget')).get(widget)))
        out.update(table(table(self.store.get('component')).get(name)))        # the page 各个部分 of the settings app
        out.update(table(table(self.mine.get('component')).get(name)))
        return out
