"""System pages for desk settings: Wi-Fi, Bluetooth, sound, display, input, power, default apps, startup,
date & language, and "more" (about + links to the rare settings).

Lists that come from the system (networks, devices, services...) load in a worker thread and refresh while the
page is on screen, so building a page (also done for search) never waits on a slow command.
"""
import os
import threading
import time
from pathlib import Path

import backend as B
import sysb as S
from gi.repository import GLib
import desk_sounds
from ds_ui import Button, Choice, Group, Info, Item, Links, Page, Section, Seg, Step, Switch, Text, Tiles

PREFS = Path.home() / '.config/archipel/system-prefs.json'


# ------------------------------------------------------------------ helpers
def pref(key, default=None):
    return B.json_get(PREFS, key, default)


def pref_set(key, value):
    B.json_set(PREFS, key, value)
    return True


def live(app, key, fn, every):
    """Run fn() in a worker thread now and then every `every` seconds while page `key` is the one on screen."""
    state = {'last': 0.0, 'was': False}

    def loop():
        while not app.closing:
            try:
                on = app.flat[app.cur][0] == key and not app.searching
            except Exception:
                on = False
            now = time.monotonic()
            if on and (not state['was'] or now - state['last'] >= every):
                state['last'] = now
                try:
                    fn()
                except Exception as e:              # a failing command must not kill the refresher
                    print('live %s: %r' % (key, e))
            state['was'] = on
            time.sleep(.3)
    threading.Thread(target=loop, daemon=True).start()


def ui_do(app, fn):
    """Run fn on the GTK thread (row lists are only changed there), then redraw."""
    def go():
        fn()
        app.request_draw()
        return False
    GLib.idle_add(go)


def bg(app, fn, done=None, fail=None, then=None):
    """Run an action in the background; fn returns bool or (ok, message). Toasts the result, then calls then()."""
    def work():
        r = fn()
        okv, msg = (r if isinstance(r, tuple) else (bool(r), done if r else fail))
        if msg:
            GLib.idle_add(app.toast, msg)
        if then:
            then()
    threading.Thread(target=work, daemon=True).start()


class Touch:
    """Remembers when the user last changed something, so a live refresh does not fight a value being dragged."""
    def __init__(self):
        self.t = {}

    def mark(self, k):
        self.t[k] = time.monotonic()

    def fresh(self, k, secs=2.5):
        return time.monotonic() - self.t.get(k, 0) < secs


def wrap(touch, key, fn):
    def f(v):
        touch.mark(key)
        return fn(v)
    return f


# ================================================================== Wi-Fi & network
def page_wifi(app):
    nets = Group(Info('正在扫描附近的网络…', 44))
    vpns = Group()
    st = {'pw_for': None, 'details': None, 'scanning': False}
    touch = Touch()

    def details_text():
        d = st['details']
        if d is None:
            return '正在读取…'
        if not d.get('ssid') and not d.get('wired'):
            return '没有连接网络'
        parts = ['已连接：%s' % (d['ssid'] or '有线网络')]
        if d.get('ip'):
            parts.append('IP %s' % d['ip'])
        if d.get('gateway'):
            parts.append('网关 %s' % d['gateway'])
        return '   '.join(parts)

    def connect(n):
        if n['secure'] and not n['saved']:
            st['pw_for'] = n['ssid']
            build(st['list'])
            app.ui.pending_edit = st.get('pw_row')
            return
        row = st['rows'].get(n['ssid'])
        if row:
            row.busy = '连接中…'
        bg(app, lambda: S.wifi_connect(n['ssid']), then=refresh)

    def with_password(ssid, pw):
        if len(pw) < 8:
            GLib.idle_add(app.toast, 'Wi‑Fi 密码至少 8 位')
            return None
        GLib.idle_add(app.toast, '正在连接 %s…' % ssid)
        okv, msg = S.wifi_connect(ssid, pw)
        GLib.idle_add(app.toast, msg)
        if okv:
            st['pw_for'] = None
        refresh()
        return None

    def forget(n):
        bg(app, lambda: S.wifi_forget(n['ssid']), '已忘记 %s' % n['ssid'], '没能忘记这个网络', then=refresh)

    def disconnect():
        bg(app, S.wifi_disconnect, '已断开', '断开失败', then=refresh)

    def build(lst):
        st['list'] = lst
        rows, st['rows'] = [], {}
        for n in lst[:24]:
            sub = '已连接' if n['active'] else ('已保存' if n['saved'] else ('需要密码' if n['secure'] else '开放网络'))
            if n['active']:
                acts = [('断开', disconnect, False), ('忘记', lambda n=n: forget(n), False)]
            elif n['saved']:
                acts = [('连接', lambda n=n: connect(n), True), ('忘记', lambda n=n: forget(n), False)]
            else:
                acts = [('连接', lambda n=n: connect(n), True)]
            lvl = 4 if n['signal'] > 75 else 3 if n['signal'] > 50 else 2 if n['signal'] > 25 else 1
            r = Item(n['ssid'], sub, ('signal', lvl, n['secure']), acts)
            st['rows'][n['ssid']] = r
            rows.append(r)
            if st['pw_for'] == n['ssid']:
                pw = Text('“%s” 的密码' % n['ssid'], '输入后按回车连接', lambda: '', lambda v, s=n['ssid']: with_password(s, v), '输入密码', secret=True)
                st['pw_row'] = pw
                rows.append(pw)
        if not rows:
            rows = [Info('附近没有找到网络。' if S.wifi_enabled() else 'Wi‑Fi 已关闭。', 44)]
        nets.rows = rows

    def refresh(rescan=False):
        lst = S.wifi_scan(rescan) if S.wifi_enabled() else []
        d = S.net_details()
        conns = [c for c in S.connections() if c['type'] == 'vpn']
        on = S.wifi_enabled()

        def apply():
            st['details'] = d
            if not touch.fresh('wifi'):
                wifi_sw.value = on
            if st['pw_for'] is None or st['pw_for'] not in [n['ssid'] for n in lst]:
                st['pw_for'] = None
            if not (app.entry.get_visible() and app.entry_row is st.get('pw_row')):    # don't rebuild under the user's typing
                build(lst)
            vpns.rows = [Switch(c['name'], 'VPN', lambda c=c: c['active'], lambda v, c=c: S.vpn_set(c['name'], v)) for c in conns] or \
                [Info('没有配置 VPN。可以在「系统与维护 → 关于与更多」里打开网络高级设置添加。', 44)]
        ui_do(app, apply)

    def rescan():
        if st['scanning']:
            return
        st['scanning'] = True
        scan_btn.label = '扫描中…'

        def done():
            st['scanning'] = False
            scan_btn.label = '重新扫描'
        bg(app, lambda: (refresh(True), done(), None)[2])

    wifi_sw = Switch('Wi‑Fi', None, S.wifi_enabled, wrap(touch, 'wifi', lambda v: (S.wifi_set_enabled(v), refresh(), True)[2]), True)
    scan_btn = Button('附近的网络', '列表每 8 秒自动刷新', '重新扫描', rescan)

    hs_name = Text('热点名称', None, lambda: pref('hotspot_ssid', os.uname().nodename + ' 热点'), lambda v: pref_set('hotspot_ssid', v), '热点名称')
    hs_pw = Text('热点密码', '至少 8 位', lambda: pref('hotspot_pw', ''), lambda v: pref_set('hotspot_pw', v) if len(v) >= 8 else False, '至少 8 位', secret=True)

    def hotspot(v):
        if v and len(pref('hotspot_pw', '')) < 8:
            GLib.idle_add(app.toast, '先设置一个至少 8 位的热点密码')
            ui_do(app, lambda: setattr(hs_sw, 'value', False))
            return None
        return S.hotspot_set(v, pref('hotspot_ssid', ''), pref('hotspot_pw', ''))
    hs_sw = Switch('开启个人热点', '开启后 Wi‑Fi 会断开，改为共享这台电脑的网络', S.hotspot_active, hotspot)

    live(app, 'wifi', refresh, 8)
    return Page('Wi‑Fi 与网络',
        Group(wifi_sw, Switch('飞行模式', '关闭所有无线：Wi‑Fi 和蓝牙', S.airplane, S.airplane_set), Info(details_text, 44)),
        Group(scan_btn),
        nets,
        Section('个人热点'),
        Group(hs_sw, hs_name, hs_pw),
        Section('VPN'),
        vpns)


# ================================================================== Bluetooth
def page_bt(app):
    mine = Group(Info('正在读取设备…', 44))
    near = Group(Info('点「搜索」查找附近可配对的设备，比如耳机、鼠标、手柄。', 50))
    st = {'confirm': None, 'scanning': False}
    touch = Touch()

    def act(fn, row, busy, done, fail):
        row.busy = busy
        bg(app, fn, done, fail, then=refresh)

    def remove(d, row):
        if st['confirm'] != d['mac']:
            st['confirm'] = d['mac']
            GLib.idle_add(app.toast, '再点一次「确认移除」，以后要重新配对才能用')
            ui_do(app, lambda: build_mine(st['paired']))
            return
        st['confirm'] = None
        act(lambda: S.bt_remove(d['mac']), row, '移除中…', '已移除 %s' % d['name'], '移除失败')

    def build_mine(paired):
        st['paired'] = paired
        rows = []
        for d in paired:
            kind = S.BT_KIND.get(d['icon'], '设备')
            bits = [kind, '已连接' if d['connected'] else '未连接']
            if d['battery'] is not None:
                bits.append('电量 %d%%' % d['battery'])
            mark = ('battery', d['battery']) if d['battery'] is not None and d['connected'] else ('dot', (.3, .82, .48) if d['connected'] else (.55, .55, .58))
            r = Item(d['name'], ' · '.join(bits), mark)
            if d['connected']:
                main = ('断开', lambda d=d, r=r: act(lambda: S.bt_disconnect(d['mac']), r, '断开中…', '已断开 %s' % d['name'], '断开失败'), False)
            else:
                main = ('连接', lambda d=d, r=r: act(lambda: S.bt_connect(d['mac']), r, '连接中…', '已连接 %s' % d['name'], '连不上：设备是否已开机、在附近？'), True)
            r.actions = [main, ('确认移除' if st['confirm'] == d['mac'] else '移除', lambda d=d, r=r: remove(d, r), st['confirm'] == d['mac'])]
            rows.append(r)
        mine.rows = rows or [Info('还没有配对的设备。', 44)]

    def build_near(nearby):
        rows = []
        for d in nearby[:20]:
            r = Item(d['name'], d['mac'], ('dot', (.55, .62, 1.0)))
            r.actions = [('配对', lambda d=d, r=r: act(lambda: S.bt_pair(d['mac']), r, '配对中…', '已配对 %s' % d['name'], '配对失败：让设备进入配对模式后再试'), True)]
            rows.append(r)
        near.rows = rows or [Info('附近没有发现新设备。让设备进入配对模式（通常是长按电源键）后再搜索。', 50)]

    def refresh():
        powered = S.bt_powered()
        paired, nearby = S.bt_devices() if powered else ([], [])
        disc = S.bt_discoverable() if powered else False

        def apply():
            if not touch.fresh('power'):
                power_sw.value = powered
                disc_sw.value = disc
            build_mine(paired)
            if not powered:
                mine.rows = [Info('蓝牙已关闭。', 44)]
            if st['scanning'] or nearby:
                build_near(nearby)
        ui_do(app, apply)

    def scan():
        if st['scanning'] or not S.bt_powered():
            return
        st['scanning'] = True
        scan_btn.label = '搜索中…'
        near.rows = [Info('正在搜索附近的设备（约 8 秒）…', 44)]

        def work():
            S.bt_scan(8)
            refresh()
            st['scanning'] = False
            scan_btn.label = '搜索'
            app.request_draw()
        threading.Thread(target=work, daemon=True).start()

    power_sw = Switch('蓝牙', None, S.bt_powered, wrap(touch, 'power', lambda v: (S.bt_set_powered(v), refresh(), True)[2]), True)
    disc_sw = Switch('可以被其他设备发现', '其他设备能搜到这台电脑「%s」' % (S.bt_name() or '这台电脑'), S.bt_discoverable, wrap(touch, 'power', S.bt_set_discoverable))
    scan_btn = Button('附近的设备', '让设备进入配对模式后点搜索', '搜索', scan)
    live(app, 'bt', refresh, 4)
    return Page('蓝牙',
        Group(power_sw, disc_sw),
        Section('我的设备'),
        mine,
        Group(scan_btn),
        near)


# ================================================================== Sound
def sound_rows(scenes):
    """One row per occasion: which instrument plays there. Choosing plays it."""
    def row(scene):
        def pick(v):
            ok = B.json_set(desk_sounds.FILE, scene, v)
            desk_sounds.play(scene)
            return ok
        return Choice(desk_sounds.SCENES[scene][0], None, desk_sounds.STYLES + [('system', '系统音效'), ('off', '不响')],
                      lambda: desk_sounds.choice(scene), pick, desk_sounds.SCENES[scene][1])
    return [row(s) for s in scenes]


def page_sound(app):
    touch = Touch()
    apps_group = Group(Info('没有正在播放声音的应用。', 44))

    def opts(kind):
        return lambda: [(d['name'], d['label']) for d in S.audio_devices(kind)]

    def default_name(kind):
        return next((d['name'] for d in S.audio_devices(kind) if d['default']), None)

    out_choice = Choice('输出设备', '正在播放的声音会一起切换过去', opts('sinks'), lambda: default_name('sinks'),
                        wrap(touch, 'out', lambda v: S.audio_set_default('sinks', v)))
    out_vol = Step('音量', None, 0, 150, lambda: S.audio_volume('sinks'), wrap(touch, 'outv', lambda v: S.audio_set_volume('sinks', v)), 50, step=1, suffix='%')
    out_mute = Switch('静音', None, lambda: S.audio_muted('sinks'), wrap(touch, 'outm', lambda v: S.audio_set_muted('sinks', v)))
    in_choice = Choice('输入设备', None, opts('sources'), lambda: default_name('sources'), wrap(touch, 'in', lambda v: S.audio_set_default('sources', v)))
    in_vol = Step('麦克风音量', None, 0, 150, lambda: S.audio_volume('sources'), wrap(touch, 'inv', lambda v: S.audio_set_volume('sources', v)), 100, step=1, suffix='%')
    in_mute = Switch('麦克风静音', None, lambda: S.audio_muted('sources'), wrap(touch, 'inm', lambda v: S.audio_set_muted('sources', v)))
    out_vol.live_apply = in_vol.live_apply = True
    app_rows = {}

    def refresh():
        sinks, sources, streams = S.audio_devices('sinks'), S.audio_devices('sources'), S.audio_apps()

        def apply():
            ds = next((d for d in sinks if d['default']), None)
            dr = next((d for d in sources if d['default']), None)
            if not out_choice.open:
                out_choice.options = [(d['name'], d['label']) for d in sinks]
                if ds and not touch.fresh('out'):
                    out_choice.value = ds['name']
            if not in_choice.open:
                in_choice.options = [(d['name'], d['label']) for d in sources]
                if dr and not touch.fresh('in'):
                    in_choice.value = dr['name']
            if ds:
                if not touch.fresh('outv') and not out_vol.dragging:
                    out_vol.value = ds['volume']
                if not touch.fresh('outm'):
                    out_mute.value = ds['muted']
            if dr:
                if not touch.fresh('inv') and not in_vol.dragging:
                    in_vol.value = dr['volume']
                if not touch.fresh('inm'):
                    in_mute.value = dr['muted']
            rows = []
            for s in streams:
                r = app_rows.get(s['index'])
                if r is None:
                    r = app_rows[s['index']] = Step(s['app'], None, 0, 150, lambda: None,
                                                    wrap(touch, 'app%d' % s['index'], lambda v, i=s['index']: S.audio_app_volume(i, v)), s['volume'], step=1, suffix='%')
                    r.live_apply = True
                elif not touch.fresh('app%d' % s['index']) and not r.dragging:
                    r.value = s['volume']
                rows.append(r)
            apps_group.rows = rows or [Info('没有正在播放声音的应用。', 44)]
        ui_do(app, apply)

    nget, nset = (lambda k, d=None: B.plugin_get('local/notifd-bell', k, d)), (lambda k, v: B.plugin_set('local/notifd-bell', k, v))
    live(app, 'sound', refresh, 2)
    return Page('声音',
        Section('输出'),
        Group(out_choice, out_vol, out_mute),
        Section('输入'),
        Group(in_choice, in_vol, in_mute),
        Section('应用音量', '每个正在播放声音的应用单独调'),
        apps_group,
        Section('提示音', '每个场合一种音色，选一个就会试放'),
        Group(Switch('通知提示音', '只管普通和紧急通知', lambda: nget('sound', True), lambda v: nset('sound', v), True),
              *sound_rows(desk_sounds.SCENES)))


# ================================================================== Display & night light
SCALES = [(1.0, '100%'), (1.25, '125%'), (1.5, '150%'), (1.75, '175%'), (2.0, '200%'), (2.25, '225%'), (2.5, '250%'), (3.0, '300%')]
TRANSFORMS = [('normal', '不旋转'), ('90', '向左 90°'), ('180', '180°'), ('270', '向右 90°')]


def page_display(app):
    outs = S.outputs()
    items = []

    def c(path, d=None):
        return (lambda: B.ncfg_get(path, d)), (lambda v: B.ncfg_set(path, v))

    bright = S.brightness()
    if bright is not None:
        br_row = Step('屏幕亮度', '内置屏幕', 1, 100, S.brightness, S.brightness_set, bright, step=1, suffix='%')
        br_row.live_apply = True
        items += [Section('亮度'), Group(br_row)]
    main = next((o for o in outs if o['name'].startswith('eDP')), outs[0] if outs else None)
    for o in outs:
        rows = [Choice('缩放', '界面和文字的大小；立即生效', SCALES if o['scale'] in dict(SCALES) else SCALES + [(o['scale'], '%d%%' % round(o['scale'] * 100))],
                       lambda o=o: o['scale'], lambda v, o=o: S.output_set(o['name'], 'scale', v), 1.0)]
        if len(o['rates']) > 1:
            rows.append(Seg('刷新率', '越高越流畅，越耗电', [(r, '%d Hz' % r) for r in o['rates']], lambda o=o: o['refresh'],
                            lambda v, o=o: S.output_set(o['name'], 'mode', o['mode_for'][v]), o['refresh']))
        if o['vrr_supported']:
            rows.append(Switch('可变刷新率', '游戏和视频更顺滑；个别应用可能闪烁', lambda o=o: o['vrr'], lambda v, o=o: S.output_set(o['name'], 'vrr', v)))
        rows.append(Choice('旋转', None, TRANSFORMS, lambda o=o: (o['logical'].get('transform') or 'Normal').lower().replace('normal', 'normal'),
                           lambda v, o=o: S.output_set(o['name'], 'transform', v), 'normal'))
        if main and o is not main:
            mw, mh = main['logical'].get('width', 0), main['logical'].get('height', 0)
            ow, oh = o['logical'].get('width', 0), o['logical'].get('height', 0)
            pos = {'right': (mw, 0), 'left': (-ow, 0), 'above': (0, -oh), 'below': (0, mh)}
            cur = 'right' if o['logical'].get('x', 0) >= mw else 'left' if o['logical'].get('x', 0) < 0 else 'above' if o['logical'].get('y', 0) < 0 else 'below'
            rows.append(Seg('位置', '相对于内置屏幕', [('left', '左边'), ('right', '右边'), ('above', '上面'), ('below', '下面')],
                            lambda cur=cur: cur, lambda v, o=o, pos=pos: S.output_set(o['name'], 'position', pos[v]), 'right'))
        if len(outs) > 1:
            rows.append(Switch('关闭这个屏幕', None, lambda: False, lambda v, o=o: S.output_set(o['name'], 'off', v)))
        title = '内置屏幕' if o['name'].startswith('eDP') else o['label']
        items += [Section(title, '%s · %d×%d · %d Hz' % (o['name'], o['width'], o['height'], o['refresh'])), Group(*rows)]
    if not outs:
        items += [Group(Info('读不到显示器信息（niri 没有响应）。', 44))]
    items += [Section('夜间模式', '傍晚到清晨把屏幕调暖，时间跟随所在城市的日出日落'),
              Group(Switch('夜间模式', None, *c('nightlight.enabled', False), False),
                    Switch('一直开启', '不管几点都保持暖色', *c('nightlight.force', False), False),
                    Step('夜间色温', '数值越低越暖', 2500, 6000, *c('nightlight.temperature_night', 4000), 4000, step=100, suffix=' K'))]
    items += [Group(Info('外接显示器插上后会出现在这里。分辨率和缩放写进 niri 配置，niri 校验通过才会生效。', 50), card=False)]
    return Page('显示', *items)


# ================================================================== Keyboard, touchpad & mouse
def page_input(app):
    def flag(dev, prop):
        return (lambda: S.input_get(dev, prop)), (lambda v: S.input_set(dev, prop, bool(v)))

    def speed(dev):
        return (lambda: round(S.input_get(dev, 'accel-speed', 'float', 0.0) * 100)), \
               (lambda v: S.input_set(dev, 'accel-speed', round(v / 100, 2) if v else None))

    def num(dev, prop, d):
        return (lambda: S.input_get(dev, prop, 'int', d)), (lambda v: S.input_set(dev, prop, int(v) if v != d else None))

    def caps_get():
        o = S.xkb_options()
        return next((x for x in o if x in ('ctrl:nocaps', 'caps:escape', 'caps:swapescape', 'ctrl:swapcaps')), '')

    def caps_set(v):
        a = S.xkb_option_set('ctrl:nocaps', None) and S.xkb_option_set('ctrl:swapcaps', None) and S.xkb_option_set('caps:', None)
        return a and (S.xkb_option_set(v, v) if v else True)

    triggers = [('Control+space', 'Ctrl + 空格'), ('Control+Shift_L', 'Ctrl + Shift'), ('Shift_L', '左 Shift')]
    ims = S.fcitx_ims()

    def set_default_im(v):
        import configparser
        p = Path.home() / '.config/fcitx5/profile'
        c = configparser.RawConfigParser(strict=False)
        c.optionxform = str
        c.read(p, encoding='utf-8')
        if not c.has_section('Groups/0'):
            return False
        c.set('Groups/0', 'DefaultIM', v)
        S._backup(p)
        with open(p, 'w', encoding='utf-8') as f:
            c.write(f, space_around_delimiters=False)
        S.run(['fcitx5-remote', '-r'])
        return True

    return Page('键盘与触控板',
        Section('触控板', '写入 niri 配置，立即生效'),
        Group(Switch('轻点即点击', '不用按下去，轻碰一下就算点击', *flag('touchpad', 'tap')),
              Switch('自然滚动', '手指往上推，页面往上走（和手机一样）', *flag('touchpad', 'natural-scroll')),
              Switch('打字时停用触控板', '避免手掌误触', *flag('touchpad', 'dwt')),
              Switch('双指点按为右键', '关闭时按右下角为右键', lambda: S.input_get('touchpad', 'click-method', 'str') == 'clickfinger',
                     lambda v: S.input_set('touchpad', 'click-method', 'clickfinger' if v else None)),
              Switch('接上鼠标时停用触控板', None, *flag('touchpad', 'disabled-on-external-mouse')),
              Step('指针速度', '0 为默认', -100, 100, *speed('touchpad'), 0, step=10, fmt=lambda v: ('+%d' % v) if v > 0 else str(v))),
        Section('鼠标'),
        Group(Step('指针速度', '0 为默认', -100, 100, *speed('mouse'), 0, step=10, fmt=lambda v: ('+%d' % v) if v > 0 else str(v)),
              Seg('指针加速', '玩游戏或做设计时常用「关闭」', [('adaptive', '开启'), ('flat', '关闭')],
                  lambda: S.input_get('mouse', 'accel-profile', 'str', 'adaptive'), lambda v: S.input_set('mouse', 'accel-profile', 'flat' if v == 'flat' else None), 'adaptive'),
              Switch('自然滚动', None, *flag('mouse', 'natural-scroll'))),
        Section('键盘'),
        Group(Step('按住多久开始重复', '按住一个键多久后开始连续输入', 150, 1000, *num('keyboard', 'repeat-delay', 600), 600, step=50, suffix=' ms'),
              Step('重复速度', '每秒重复几次', 10, 80, *num('keyboard', 'repeat-rate', 25), 25, step=5, suffix=' 次/秒'),
              Switch('开机打开数字锁定', None, *flag('keyboard', 'numlock')),
              Choice('Caps Lock 键', None, [('', '大写锁定（默认）'), ('ctrl:nocaps', '当作 Ctrl'), ('caps:escape', '当作 Esc'),
                                           ('caps:swapescape', '和 Esc 互换'), ('ctrl:swapcaps', '和 Ctrl 互换')], caps_get, caps_set, '')),
        Section('输入法', 'Fcitx 5'),
        Group(Seg('切换中英文', None, triggers, S.fcitx_trigger, S.fcitx_set_trigger, 'Control+space'),
              Choice('默认输入法', '新打开的窗口先用哪个', ims or [('pinyin', '拼音')], S.fcitx_default_im, set_default_im, 'pinyin'),
              Switch('切换时显示提示', '切换输入法时在光标旁显示当前输入法', lambda: S.fcitx_get('Behavior', 'ShowInputMethodInformation', 'True') == 'True',
                     lambda v: S.fcitx_set('Behavior', 'ShowInputMethodInformation', 'True' if v else 'False'), True),
              Switch('所有窗口共用一个状态', '在一个窗口切到中文，其他窗口也是中文', lambda: S.fcitx_get('Behavior', 'ShareInputState', 'No') == 'All',
                     lambda v: S.fcitx_set('Behavior', 'ShareInputState', 'All' if v else 'No')),
              Button('词库、皮肤和更多', '打开 Fcitx 5 的完整设置', '打开', lambda: S.spawn(['fcitx5-configtool']))))


# ================================================================== Power & battery
IDLE_TIMES = [(0, '从不'), (60, '1 分钟'), (120, '2 分钟'), (300, '5 分钟'), (600, '10 分钟'), (660, '11 分钟'), (900, '15 分钟'), (1800, '30 分钟'), (3600, '1 小时')]
LID = [('suspend', '睡眠'), ('lock', '只锁屏'), ('ignore', '什么都不做'), ('poweroff', '关机')]


def page_power(app):
    st = {'bat': S.battery()}

    def bat_text():
        b = st['bat']
        if not b:
            return '这台电脑没有电池。'
        status = {'Charging': '正在充电', 'Discharging': '正在用电池', 'Full': '已充满', 'Not charging': '已接电源，未在充电'}.get(b['status'], b['status'])
        if b['status'] == 'Not charging' and b['limit'] and b['capacity'] and b['capacity'] >= b['limit'] - 2:
            status = '已接电源，到达充电上限 %d%%，暂停充电' % b['limit']
        parts = ['电量 %d%%' % b['capacity'], status]
        if b['watts'] and b['status'] == 'Discharging':
            parts.append('耗电 %.1f W' % b['watts'])
        return ' · '.join(parts)

    def health_text():
        b = st['bat']
        if not b or b['health'] is None:
            return ''
        verdict = '良好' if b['health'] >= 85 else '一般' if b['health'] >= 70 else '偏低，可以考虑更换'
        return '电池健康度 %d%%（%s）· 已循环 %s 次。经常插电使用时，把充电上限设在 80%% 左右能明显延缓老化。' % (
            b['health'], verdict, b['cycles'] if b['cycles'] is not None else '—')

    def refresh():
        st['bat'] = S.battery()
        app.request_draw()

    def idle(name, usual=0):
        def get():
            b = B.ncfg_get('idle.behavior.%s' % name)
            b = b if isinstance(b, dict) else {}
            # Match bar/services/session.py exactly so the UI never lies about active timeouts
            enabled = b.get('enabled', bool(b) or bool(usual))
            if not enabled:
                return 0
            return int(float(b.get('timeout', usual or 600)))

        def set_(v):
            if not v:
                return B.ncfg_set('idle.behavior.%s.enabled' % name, False)
            return B.ncfg_set('idle.behavior.%s.timeout' % name, float(v)) and B.ncfg_set('idle.behavior.%s.enabled' % name, True)
        return get, set_

    def idle_opts(name, usual=0):
        cur = idle(name, usual)[0]()
        opts = list(IDLE_TIMES)
        if cur and cur not in dict(opts):
            opts.append((cur, '%d 分钟' % round(cur / 60) if cur >= 60 else '%d 秒' % cur))
            opts.sort(key=lambda x: x[0])
        return opts

    def charge(v):
        GLib.idle_add(app.toast, '请在弹出的窗口里输入系统密码')
        okv = S.charge_limit_set(v)
        refresh()
        GLib.idle_add(app.toast, ('充电上限已设为 %d%%' % v) if okv else '没有改：密码窗口被取消了')
        return None if okv else False

    lid_now = {'bat': S.lid_action(False), 'ac': S.lid_action(True)}

    def lid(which):
        def set_(v):
            GLib.idle_add(app.toast, '请在弹出的窗口里输入系统密码')
            new = dict(lid_now, **{which: v})
            okv = S.lid_set(new['bat'], new['ac'])
            if okv:
                lid_now.update(new)
            GLib.idle_add(app.toast, '合盖操作已更改' if okv else '没有改：密码窗口被取消了')
            return None if okv else False
        return set_

    b = st['bat']
    items = [Group(Info(bat_text, 44), Info(health_text, 50)) if b else Group(Info(bat_text, 44)),
             Section('性能模式'),
             Group(Seg('模式', '平衡适合日常；性能会更吵更热', [('power-saver', '省电'), ('balanced', '平衡'), ('performance', '性能')],
                       S.power_profile, S.power_set_profile, 'balanced'))]
    if b and b['limit'] is not None:
        items += [Section('电池保护', '修改需要输入一次系统密码；重启后依然有效'),
                  Group(Seg('充电上限', '充到这里就停', [(60, '60%'), (70, '70%'), (80, '80%'), (90, '90%'), (100, '充满')],
                            lambda: st['bat']['limit'], charge, 100))]
    items += [Section('空闲时', '没有操作多久之后（与后台 swayidle 策略完全一致）'),
              Group(Choice('关闭屏幕', None, idle_opts('screen-off', 660), *idle('screen-off', 660), 660),
                    Choice('自动锁屏', None, idle_opts('lock', 0), *idle('lock', 0), 0),
                    Choice('自动睡眠', '睡眠前会先锁屏', idle_opts('lock-and-suspend', 0), *idle('lock-and-suspend', 0), 0),
                    Switch('睡眠前锁屏', '合盖或手动睡眠时也先锁屏', lambda: B.ncfg_get('lockscreen.lock_before_suspend', True),
                           lambda v: B.ncfg_set('lockscreen.lock_before_suspend', v), True)),
              Section('合上盖子时', '修改需要输入一次系统密码'),
              Group(Choice('用电池时', None, LID, lambda: lid_now['bat'], lid('bat'), 'suspend'),
                    Choice('接电源时', None, LID, lambda: lid_now['ac'], lid('ac'), 'suspend'))]
    live(app, 'power', refresh, 5)
    return Page('电源与电池', *items)


# ================================================================== Default apps
def page_defaults(app):
    group = Group(Info('正在读取…', 44))

    def load():
        rows = []
        for kind, label, _m in S.DEFAULT_KINDS:
            cands = S.default_candidates(kind)
            if not cands:
                continue
            cur = S.default_app(kind)
            rows.append(Choice(label, None, cands, lambda cur=cur: cur, lambda v, k=kind: S.default_set(k, v), None, '未设置'))

        def apply():
            group.rows = rows or [Info('没有找到可选的应用。', 44)]
        ui_do(app, apply)
    threading.Thread(target=load, daemon=True).start()
    return Page('默认应用',
        Section('用什么打开', '点开右边的选项换一个；只列出声明能打开这类文件的应用'),
        group)


# ================================================================== Startup apps & services
def _nice_cmd(args):
    if not args:
        return '命令'
    if len(args) == 1 and ' ' in args[0]:                   # sh -c style one-liner
        words = [w for w in args[0].replace('||', ' ').replace('&&', ' ').split() if not w.startswith(('-', '$', '>'))]
        return os.path.basename(words[-1]) if words else args[0][:30]
    meaningful = [a for a in args if not a.startswith('-') and '=' not in a and a not in ('env', 'python3', 'bash', 'sh')]
    return os.path.basename(meaningful[0]) if meaningful else os.path.basename(args[0])


def page_startup(app):
    apps_g = Group(Info('正在读取…', 44))
    niri_g = Group()
    svc_g = Group()

    def load():
        auto = S.autostart_entries()
        spawns = S.niri_startup()
        svcs = S.user_services()
        all_apps = sorted(((d, a['name']) for d, a in S.desktop_apps().items() if not a['nodisplay']), key=lambda x: x[1].lower())

        def apply():
            rows = [Switch(e['name'], '系统自带' if not e['user'] else '你添加的', lambda e=e: e['enabled'],
                           lambda v, e=e: S.autostart_set(e['id'], v)) for e in auto]
            have = {e['id'] for e in auto}

            def add(did):
                okv = S.autostart_add(did)
                GLib.idle_add(app.toast, '已加入开机启动' if okv else '添加失败')
                threading.Thread(target=load, daemon=True).start()
                return None
            rows.append(Choice('添加开机启动的应用', None, [(d, n) for d, n in all_apps if d not in have], lambda: None, add, None, '选择应用'))
            apps_g.rows = rows
            niri_g.rows = [Switch(_nice_cmd(sp['args']), (' '.join(sp['args']))[:70], lambda sp=sp: sp['enabled'],
                                  lambda v, sp=sp: S.niri_startup_set(sp['raw'], v)) for sp in spawns] or [Info('niri 配置里没有启动命令。', 44)]
            svc_g.rows = [Switch(s['unit'].replace('.service', ''), (s['desc'] if s['desc'] != s['unit'] else '') + ('' if s['active'] else ('（未运行）' if s['enabled'] else '')),
                                 lambda s=s: s['enabled'], lambda v, s=s: S.service_set(s['unit'], v)) for s in svcs] or [Info('没有用户服务。', 44)]
        ui_do(app, apply)
    threading.Thread(target=load, daemon=True).start()
    return Page('开机启动',
        Section('应用', '登录后自动打开'),
        apps_g,
        Section('niri 启动命令', 'niri 配置里的 spawn-at-startup；关掉的会保留在配置里，随时能打开'),
        niri_g,
        Section('后台服务', '用户级 systemd 服务；关掉会立即停止并且不再开机启动'),
        svc_g)


# ================================================================== Date, time & language
ZONES = [('Asia/Shanghai', '北京 / 上海'), ('Asia/Hong_Kong', '香港'), ('Asia/Taipei', '台北'), ('Asia/Tokyo', '东京'), ('Asia/Singapore', '新加坡'),
         ('Europe/London', '伦敦'), ('Europe/Berlin', '柏林'), ('America/New_York', '纽约'), ('America/Chicago', '芝加哥'),
         ('America/Los_Angeles', '洛杉矶'), ('UTC', 'UTC')]


def page_datetime(app):
    ti = S.time_info()
    zones = list(ZONES)
    if ti['tz'] and ti['tz'] not in dict(zones):
        zones.append((ti['tz'], ti['tz']))

    def now_text():
        t = time.localtime()
        d = ti
        return '%s · 时区 %s%s' % (time.strftime('%Y 年 %-m 月 %-d 日 %H:%M', t), d['tz'], ' · 已自动同步' if d['synced'] else '')

    def set_tz(v):
        if v not in S.timezones():
            GLib.idle_add(app.toast, '没有这个时区，格式像 Asia/Shanghai')
            return None
        GLib.idle_add(app.toast, '如果弹出密码窗口，请输入系统密码')
        okv = S.set_timezone(v)
        if okv:
            ti.update(S.time_info())
            if v not in dict(zones):
                zones.append((v, v))
            tz_choice.options = zones
            tz_choice.value = v
            app.request_draw()
        GLib.idle_add(app.toast, '时区已改为 %s' % v if okv else '没有改：密码窗口被取消了')
        return None

    def set_coord(key):
        def fn(v):
            s = (v or '').strip()
            if not s:
                return B.ncfg_set('weather.' + key, '')
            try:
                return B.ncfg_set('weather.' + key, round(float(s), 4))
            except ValueError:
                return False
        return fn

    tz_choice = Choice('时区', None, zones, lambda: ti['tz'], set_tz, None)
    langs = [('zh_CN.UTF-8', '简体中文'), ('en_US.UTF-8', 'English')]
    return Page('日期、语言与天气',
        Group(Info(now_text, 44)),
        Section('时间'),
        Group(Switch('自动同步时间', '联网自动校准；可能需要输入系统密码', lambda: ti['ntp'], S.set_ntp, True),
              tz_choice,
              Text('其他时区', '输入如 Europe/Paris，回车确认', lambda: '', set_tz, 'Region/City')),
        Section('城市与天气', '天气预报、夜间模式日出日落时间都用这里的位置；填写经纬度后优先按坐标查询'),
        Group(Text('城市', '如「北京」或 Shanghai', lambda: B.ncfg_get('location.address', ''), lambda v: B.ncfg_set('location.address', v), '没有设置'),
              Text('手动纬度 (Latitude)', '留空则按城市自动定位，如 37.8706', lambda: str(B.ncfg_get('weather.latitude', '') or ''), set_coord('latitude'), '自动'),
              Text('手动经度 (Longitude)', '留空则按城市自动定位，如 112.5489', lambda: str(B.ncfg_get('weather.longitude', '') or ''), set_coord('longitude'), '自动'),
              Step('天气刷新间隔', '多久从 Open-Meteo 同步一次', 10, 120, lambda: int(B.ncfg_get('weather.interval_min', 30) or 30),
                   lambda v: B.ncfg_set('weather.interval_min', int(v)), 30, step=5, suffix=' 分钟')),
        Section('语言', '界面语言写进 niri 的环境变量，重新登录后所有应用生效'),
        Group(Seg('界面语言', None, langs, S.session_lang, S.set_session_lang, 'en_US.UTF-8'),
              Info('启动器（Super + 空格）始终是中文；输入法在「键盘与触控板」里设置。', 44)))


# ================================================================== More & about
def page_more(app):
    a = S.about()
    gnome = lambda panel: (lambda: S.spawn(['env', 'XDG_CURRENT_DESKTOP=GNOME', 'gnome-control-center', panel]))
    links = [('打印机', '添加打印机、查看打印队列', lambda: S.spawn(['system-config-printer'])),
             ('用户账户', '头像、密码、自动登录', gnome('users')),
             ('网络高级设置', 'VPN、代理、有线网络、固定 IP', gnome('network')),
             ('隐私与安全', '位置服务、文件历史、屏幕锁定', gnome('privacy')),
             ('NVIDIA 显卡', '独立显卡设置', lambda: S.spawn(['nvidia-settings'])),
             ('全部 GNOME 设置', '这里没有的其他设置', gnome(''))]
    rows = [Item(t, sub, None, [('打开', fn, False)]) for t, sub, fn in links]
    return Page('更多与关于',
        Section('关于这台电脑'),
        Group(Item(a.get('cpu') or '处理器', '%s 核 · 内存 %s' % (a.get('cores'), a.get('mem'))),
              Item(a.get('gpu') or '显卡', '显卡'),
              Item(a.get('os', 'Linux'), '内核 %s · 主机名 %s' % (a.get('kernel'), a.get('host'))),
              Item('磁盘', a.get('disk'))),
        Section('其他设置', '一年用不了几次的设置，直接跳到对应的程序'),
        Group(*rows))


# ================================================================== Home
NOTIFD_STATE = Path.home() / '.local/state/notifd/state.json'


def _dnd():
    try:
        import json
        return bool(json.loads(NOTIFD_STATE.read_text()).get('dnd'))
    except (OSError, ValueError):
        return False


def _set_dnd(on):
    return S.ok(['busctl', '--user', 'call', 'dev.pr.Notifd', '/dev/pr/Notifd', 'dev.pr.Notifd', 'SetDND', 'b', 'true' if on else 'false'])


def _ago_text(ts):
    d = max(0, int(time.time() - int(ts or 0)))
    if d < 60:
        return '刚刚'
    if d < 3600:
        return '%d 分钟前' % (d // 60)
    if d < 86400:
        return '%d 小时前' % (d // 3600)
    return '%d 天前' % (d // 86400)


def page_home(app):
    def go(key, part='', flash_title=''):
        return lambda: app.go(key, part=part, flash_title=flash_title)

    import theme_engine as TE
    t = {
        'dark': dict(title='深色模式', icon='palette', set=lambda v: TE.system_scheme_set('dark' if v else 'light'), go=go('theme')),
        'wifi': dict(title='Wi‑Fi', icon='wifi', set=S.wifi_set_enabled, go=go('wifi')),
        'bt': dict(title='蓝牙', icon='bluetooth', set=S.bt_set_powered, go=go('bt')),
        'night': dict(title='夜间模式', icon='moon', set=lambda v: B.ncfg_set('nightlight.enabled', v), go=go('display')),
        'dnd': dict(title='勿扰', icon='bell', set=_set_dnd, go=go('noti')),
        'saver': dict(title='省电模式', icon='leaf', set=lambda v: S.power_set_profile('power-saver' if v else 'balanced'), go=go('power')),
    }
    tiles = Tiles([t[k] for k in ('dark', 'wifi', 'bt', 'night', 'dnd', 'saver')])
    st = {'summary': '', 'has_recent': False}
    prof_g = Group()
    recent_g = Group()

    def summary():
        return st['summary'] or '正在读取当前桌面状态…'

    def rebuild_cards():
        # Quick Profile Switcher
        profs = B.profiles_list()
        if profs:
            prows = []
            for p in profs[:4]:
                def apply_p(pid=p['id'], nm=p['name']):
                    def fn():
                        ok = B.profile_apply(pid)
                        for k, pg in list(app.pages.items()):
                            if k != 'home':
                                pg.sync()
                        rebuild_cards()
                        app.toast(('已切换到方案「%s」' % nm) if ok else '切换失败')
                    return fn
                prows.append(Item(p['name'], '%s · 顶栏 %s · 风格 %s' % (p['saved_at'], p['face'], p['style']),
                                  None, [('切换', apply_p(), True)]))
            prows.append(Item('管理全部配置方案与备份', '保存新方案、导入导出或回滚快照', None, [('去管理', go('presets'), False)], on_click=go('presets')))
            prof_g.rows = prows
        else:
            prof_g.rows = [Item('保存当前桌面为一套方案', '像 Noctalia / DMS 一样一键保存与切换整套配色、顶栏与窗口布局',
                                None, [('去保存', go('presets'), True)], on_click=go('presets'))]
        # Recent edits
        rec = B.recent_list(6)
        st['has_recent'] = bool(rec)
        recent_g.rows = [
            Item(r['title'], '%s · %s' % (r.get('page_title') or r['page'], _ago_text(r.get('at'))),
                 None, [('直达', go(r['page'], r.get('part', ''), r['title']), False)],
                 on_click=go(r['page'], r.get('part', ''), r['title']))
            for r in rec
        ]

    def refresh():
        is_dark = TE.system_scheme_get() == 'dark'
        on = {'dark': is_dark, 'wifi': S.wifi_enabled(), 'bt': S.bt_powered(), 'night': bool(B.ncfg_get('nightlight.enabled', False)),
              'dnd': _dnd(), 'saver': S.power_profile() == 'power-saver'}
        d = S.net_details()
        paired = [x for x in S.bt_devices()[0] if x['connected']] if on['bt'] else []
        b = S.battery()
        prof = {'power-saver': '省电', 'balanced': '平衡', 'performance': '性能'}.get(S.power_profile(), '')
        pal_id = TE.current_palette_id()
        pal_name = TE.PALETTE_BY_ID.get(pal_id, {}).get('name', '壁纸取色' if pal_id == 'wallpaper' else pal_id)
        face_name = {'fused': '连体玻璃', 'capsules': '胶囊', 'words': '纯文字', 'stickers': '贴纸'}.get(B.ncfg_get('bar.default.face', 'capsules'), '')
        subs = {'dark': ('深色 · ' if is_dark else '浅色 · ') + pal_name,
                'wifi': d['ssid'] if (on['wifi'] and d['ssid']) else ('未连接' if on['wifi'] else '关'),
                'bt': ('、'.join(x['name'] for x in paired) if paired else '开，未连接') if on['bt'] else '关',
                'night': ('开' if on['night'] else '关') + ' · %d K' % int(B.ncfg_get('nightlight.temperature_night', 4000)),
                'dnd': '只有紧急通知会响' if on['dnd'] else '关',
                'saver': '当前：%s' % prof if prof else ''}
        parts = ['%s · %s' % ('深色' if is_dark else '浅色', pal_name)]
        if face_name:
            parts.append('顶栏 %s' % face_name)
        if b:
            parts.append('电池 %d%%%s' % (b['capacity'], '（接电源）' if b['ac'] else ''))
        if d.get('ip'):
            parts.append('IP %s' % d['ip'])
        parts.append(time.strftime('%-m月%-d日 %A').replace('Monday', '周一').replace('Tuesday', '周二').replace('Wednesday', '周三')
                     .replace('Thursday', '周四').replace('Friday', '周五').replace('Saturday', '周六').replace('Sunday', '周日'))

        def apply():
            for k, it in t.items():
                if time.monotonic() - it.get('touched', 0) > 3:
                    it['on'] = on[k]
                it['sub'] = subs[k]
            st['summary'] = ' · '.join(parts)
            rebuild_cards()
        ui_do(app, apply)

    links = Links([
        ('theme', '主题与风格', '深浅色、材质、色盘与取色', 'palette'),
        ('wallpaper', '壁纸', '静态图库与动态壁纸统一管理', 'image'),
        ('parts', '顶栏组件', '拖拽排列与单组件微调', 'bar'),
        ('glass', '透明与模糊', '窗口透明、磨砂与终端单独设', 'sparkle'),
        ('rules', '窗口规则', '点选窗口设浮动、不透明与隐私', 'window'),
        ('shortcuts', '快捷键', '搜索过滤、行内直接录制改绑', 'shortcut'),
    ], lambda k: go(k)())
    rebuild_cards()
    live(app, 'home', refresh, 3)
    return Page(
        '首页',
        Group(Info(summary, 38), card=False),
        Group(tiles, card=False),
        Section('一键切换桌面方案', '快速切换整套外观、顶栏与窗口配置'),
        prof_g,
        Section('最近修改的设置', '点一下直接跳回那一行继续调整').when(lambda: st['has_recent']),
        recent_g.when(lambda: st['has_recent']),
        Section('高频直达'),
        Group(links, card=False),
        on_sync=rebuild_cards,
    )
