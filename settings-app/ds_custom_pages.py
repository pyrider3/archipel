"""High-customization pages for Archipel Desk Settings (Noctalia / DMS style):
Theme & Palette Studio, Multi-monitor & Services, Window Rules, Lock Screen, Keybinds, Profiles & Backups.
"""
import subprocess
import threading
import time
from pathlib import Path

from gi.repository import GLib

import backend as B
import sysb as S
import theme_engine as TE
from ds_ui import Button, Choice, ColorPick, Group, Info, Item, Page, PaletteCards, Section, Seg, Step, Switch, Text


def C(path, default=None):
    return (lambda: B.ncfg_get(path, default)), (lambda v: B.ncfg_set(path, v))


# ================================================================== 1. Theme & Palette Studio
def page_theme(app):
    color_rows = {}

    def refresh_rows():
        for k, row in color_rows.items():
            row.value = TE.custom_color_get(k, '')
        app.request_draw()

    def apply_pal(pid):
        ok = TE.apply_palette(pid)
        if ok:
            GLib.idle_add(refresh_rows)
        return ok

    def extract_wall():
        app.toast('正在从壁纸提取配色…')

        def work():
            hx = TE.extract_wallpaper_palette()

            def done():
                if hx:
                    pal_cards.value = 'wallpaper'
                    refresh_rows()
                    app.toast('已从壁纸生成主题色 %s' % hx.upper())
                else:
                    app.toast('未找到当前静态壁纸，先在「壁纸」里选一张')
                return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()

    def reset_colors():
        B.ncfg_set('colors', {})
        if B.json_get(TE.STYLE_FILE, 'accent', 'auto') != 'auto':
            B.json_set(TE.STYLE_FILE, 'accent', 'auto')
        refresh_rows()
        app.toast('已清空自定义颜色，回到当前色盘')

    def hex_row(key, title, sub):
        r = ColorPick(
            title, sub,
            lambda k=key: TE.custom_color_get(k, ''),
            lambda v, k=key: TE.custom_color_set(k, v),
            preview=lambda k=key: TE.effective_color(k),
            reset=lambda k=key: TE.custom_color_set(k, ''),
            pick=TE.pick_screen_color,
        )
        color_rows[key] = r
        return r

    pal_cards = PaletteCards(TE.PALETTES, TE.current_palette_id, apply_pal)
    sched_custom = lambda: B.ncfg_get('theme.schedule', 'off') == 'custom'

    return Page(
        '主题色盘',
        Section('系统与应用深浅色', '同步 GNOME / GTK / Qt 及桌面组件明暗外观'),
        Group(
            Seg('系统深浅色', '立即切换系统配色偏好（color-scheme）', [('dark', '深色'), ('light', '浅色')],
                TE.system_scheme_get, TE.system_scheme_set, 'dark'),
            Switch('同步 GTK3 / GTK4 应用', '写入 gtk-3.0 与 gtk-4.0 的 settings.ini', *C('theme.sync_gtk', True), True),
            Switch('同步 Qt5ct / Qt6ct', '仅当本机存在 qt5ct/qt6ct 配置时写入', *C('theme.sync_qt', False), False),
            Switch('同步 Archipel 桌面明暗', '切换系统深浅色时联动顶栏与岛的明暗模式', *C('theme.sync_shell', True), True),
            Switch('联动连体玻璃深浅', '切换深浅色时同时调整通透液态连体顶栏的深浅', *C('theme.sync_bar_tone', False), False),
            Switch('强调色同步到 niri 聚焦描边', '换色盘或取色时同时更新窗口描边颜色', *C('theme.sync_niri_accent', False), False),
            Seg('自动切换深浅色', '按日出日落或指定时刻自动切换系统与桌面明暗',
                [('off', '关闭'), ('sun', '日出日落'), ('custom', '定时')],
                *C('theme.schedule', 'off'), 'off'),
            Text('浅色开始时间', '24 小时制，如 07:00', *C('theme.light_at', '07:00'), '07:00').when(sched_custom),
            Text('深色开始时间', '24 小时制，如 19:00', *C('theme.dark_at', '19:00'), '19:00').when(sched_custom),
        ),
        Section('预设色盘库', '点击卡片立即切换整套明暗配色（兼容 Noctalia palette.json）'),
        Group(pal_cards, card=False),
        Section('壁纸自动取色', '从当前静态壁纸提取主色并生成协调的深浅色盘'),
        Group(
            Button('从当前壁纸生成色盘', '使用 Oklab 色彩空间提取壁纸主色', '立即取色', extract_wall),
            Switch('更换壁纸时自动取色', '切换静态壁纸或幻灯片轮播时自动更新色盘', *C('theme.auto_wallpaper', False), False),
            Switch('取色后仍保持纯黑夜色底', '适合 OLED 屏幕，仅取强调色与点缀色', *C('theme.keep_pure_black', False), False),
        ),
        Section('自定义 HEX 色板', '点击色号直接输入 #RRGGBB，或点「吸管」从屏幕任意位置取色'),
        Group(
            hex_row('accent', '强调色 (Accent)', '选中状态、开关、进度条、聚焦高亮'),
            hex_row('text', '主文字色 (Text)', '顶栏、卡片与弹出岛的文字颜色'),
            hex_row('surface', '表面 / 胶囊底色 (Surface)', '顶栏胶囊与连体黑底颜色'),
            hex_row('bg', '面板 / 岛背景色 (Background)', '通知卡片与弹出岛的背景底色'),
            hex_row('error', '警示 / 错误色 (Error)', '紧急通知、倒计时结束与警告标记'),
            Button('恢复色盘默认颜色', '清除上面的全部手写 HEX 覆盖', '全部恢复', reset_colors),
        ),
    )


# ================================================================== 2. Multi-monitor & Services
SERVICE_META = [
    ('tray', '系统托盘服务', '登记与转发应用托盘图标（SNI）'),
    ('notifications', '通知守护进程 (notifd)', '桌面通知弹窗、历史记录与铃铛'),
    ('weather', '天气服务', '按城市或经纬度定期拉取 Open-Meteo 天气'),
    ('wallpaper', '壁纸服务', '多屏静态壁纸、过渡动画与幻灯片轮播'),
    ('session', '会话与锁屏守护', '自动息屏、自动锁屏、睡眠前锁屏与 Polkit 密码弹窗'),
    ('nightlight', '夜间模式与自动深浅色', '色温调节与按日出日落自动切换明暗'),
    ('reminders', '日程提醒服务', '规划系统日程开始前的自动弹窗提醒'),
    ('helpers', '辅助岛守护', '自动维护启动器、程序坞与 OSD 等常驻岛'),
]

MON_LAYOUTS = [
    ('default', '跟随全局默认'),
    ('minimal', '精简（时钟 + 状态）'),
    ('center_only', '仅中间（窗口与工作区）'),
    ('clock_only', '极简（仅时钟与通知）'),
]


def _mon_layout_preset(name):
    if name == 'minimal':
        return dict(start=['clock'], center=[], end=['bell', 'status'])
    if name == 'center_only':
        return dict(start=['clock'], center=['ruler'], end=[])
    if name == 'clock_only':
        return dict(start=['clock'], center=[], end=['bell'])
    return None


def page_monitors(app):
    outs = S.outputs()
    mon_items = []
    if not outs:
        mon_items.append(Group(Info('未检测到显示器（niri 无响应）。', 44)))
    for o in outs:
        name = o['name']
        label = ('内置屏幕 · %s' % name) if name.startswith('eDP') else ('%s · %s' % (o['label'], name))

        def get_preset(n=name):
            d = B.ncfg_get('output."%s"' % n) or {}
            if not any(k in d for k in ('start', 'center', 'end')):
                return 'default'
            cur = {k: d.get(k, []) for k in ('start', 'center', 'end')}
            for key in ('minimal', 'center_only', 'clock_only'):
                if cur == _mon_layout_preset(key):
                    return key
            return 'custom'

        def set_preset(v, n=name):
            d = dict(B.ncfg_get('output."%s"' % n) or {})
            if v == 'default':
                for k in ('start', 'center', 'end'):
                    d.pop(k, None)
            else:
                p = _mon_layout_preset(v)
                if p:
                    d.update(p)
            return B.ncfg_set('output."%s"' % n, d)

        mon_items += [
            Section(label, '%d×%d · %d Hz · 缩放 %d%%' % (o['width'], o['height'], o['refresh'], round(o['scale'] * 100))),
            Group(
                Switch('在此屏幕显示顶栏', '关闭后仅移除该屏幕上的顶栏', *C('output."%s".enabled' % name, True), True),
                Choice('此屏幕顶栏布局', '可为副屏单独设置精简组件布局', MON_LAYOUTS, get_preset, set_preset, 'default'),
                Button('前往壁纸页设置独立壁纸', '可在「外观 → 壁纸」按屏幕单独指定壁纸', '选壁纸', lambda: app.go('wallpaper')),
            ),
        ]

    svc_rows = [
        Switch(title, desc, *C('services.%s' % key, True), True)
        for key, title, desc in SERVICE_META
    ]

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

    return Page(
        '多屏与服务',
        *mon_items,
        Section('后台服务开关', '不需要的功能可单独关闭；保存后立即生效，部分守护进程重启顶栏后彻底退出'),
        Group(*svc_rows),
        Section('天气数据源微调', '默认使用「系统 → 日期、语言与城市」中的城市名；填写经纬度后优先按坐标查询'),
        Group(
            Text('手动纬度 (Latitude)', '留空则按城市名自动定位，如 37.8706', lambda: str(B.ncfg_get('weather.latitude', '') or ''), set_coord('latitude'), '自动'),
            Text('手动经度 (Longitude)', '留空则按城市名自动定位，如 112.5489', lambda: str(B.ncfg_get('weather.longitude', '') or ''), set_coord('longitude'), '自动'),
            Step('天气刷新间隔', '多久从 Open-Meteo 同步一次', 10, 120, *C('weather.interval_min', 30), 30, step=5, suffix=' 分钟'),
        ),
    )


# ================================================================== 3. Window Rules
def page_rules(app):
    rules_holder = Group()
    st = {'app_id': ''}

    def open_choices():
        existing = set(B.niri_rules())
        cands = [(a, '%s (%s)' % (n, a) if n != a else a) for a, n in B.windows_open() if a not in existing]
        return cands or [('', '（当前没有未配置的新窗口）')]

    def add_rule(app_id):
        app_id = (app_id or '').strip()
        if not app_id:
            return None
        ok = B.niri_rule_set(app_id, 'floating', 'yes')
        GLib.idle_add(rebuild)
        GLib.idle_add(app.toast, ('已为 %s 添加规则' % app_id) if ok else 'niri 校验失败，已回滚')
        return None

    def del_rule(app_id):
        def go():
            ok = B.niri_rule_delete(app_id)
            rebuild()
            app.toast(('已删除 %s 的规则' % app_id) if ok else '删除失败')
        return go

    def set_field(app_id, key):
        def fn(v):
            ok = B.niri_rule_set(app_id, key, v)
            return ok
        return fn

    def rebuild():
        rules = B.niri_rules()
        rows = []
        if not rules:
            rows = [Info('还没有按应用自定义的窗口规则。从上面选一个正在运行的应用，或直接输入 app-id 添加。', 52)]
        else:
            for aid, r in rules.items():
                name = B.app_name(aid)
                head = ('%s · %s' % (name, aid)) if name != aid else aid
                rows.append(Item(head, '以下规则写进 desk-appearance.kdl 并经 niri validate 校验', None, [('删除规则', del_rule(aid), False)]))
                rows.append(Seg(
                    '打开方式', None, [('keep', '默认'), ('yes', '总是浮动'), ('no', '总是平铺')],
                    lambda a=aid: B.niri_rules().get(a, {}).get('floating', 'keep'),
                    set_field(aid, 'floating'), 'keep',
                ))
                rows.append(Switch(
                    '打开时最大化', None,
                    lambda a=aid: bool(B.niri_rules().get(a, {}).get('maximized', False)),
                    set_field(aid, 'maximized'), False,
                ))
                rows.append(Seg(
                    '默认列宽', None, [('keep', '默认'), ('33', '1/3'), ('50', '1/2'), ('67', '2/3'), ('80', '80%'), ('100', '100%')],
                    lambda a=aid: str(B.niri_rules().get(a, {}).get('width', 'keep')),
                    set_field(aid, 'width'), 'keep',
                ))
                rows.append(Seg(
                    '背景模糊', None, [('keep', '默认'), ('on', '强制模糊'), ('off', '禁止模糊')],
                    lambda a=aid: B.niri_rules().get(a, {}).get('blur', 'keep'),
                    set_field(aid, 'blur'), 'keep',
                ))
                rows.append(Choice(
                    '单独圆角', None,
                    [('keep', '跟随全局'), (0, '0 px（直角）'), (8, '8 px'), (12, '12 px'), (16, '16 px'), (24, '24 px')],
                    lambda a=aid: B.niri_rules().get(a, {}).get('radius', 'keep'),
                    set_field(aid, 'radius'), 'keep',
                ))
                rows.append(Step(
                    '单独不透明度', '100% 为不覆盖', 30, 100,
                    lambda a=aid: int(B.niri_rules().get(a, {}).get('opacity', 100)),
                    lambda v, a=aid: B.niri_rule_set(a, 'opacity', None if v >= 100 else int(v)),
                    100, step=5, fmt=lambda v: '%d%%' % v if v < 100 else '默认',
                ))
                rows.append(Text(
                    '打开到指定工作区', '填写工作区名称，留空跟随当前工作区',
                    lambda a=aid: str(B.niri_rules().get(a, {}).get('workspace', '')),
                    set_field(aid, 'workspace'), '留空不限',
                ))
                rows.append(Switch(
                    '录屏与共享屏幕时隐藏此窗口', '适合密码管理器、聊天软件等隐私窗口',
                    lambda a=aid: bool(B.niri_rules().get(a, {}).get('block_capture', False)),
                    set_field(aid, 'block_capture'), False,
                ))
        rules_holder.rows = rows
        app.request_draw()

    rebuild()
    return Page(
        '窗口规则',
        Section('添加应用规则', '像 Noctalia / Hyprland 规则编辑器一样，按 app-id 精确控制每个窗口的行为'),
        Group(
            Choice('从正在运行的窗口添加', '点击后会创建一个默认规则，随后在下方自由调整', open_choices, lambda: None, add_rule, None, '选择窗口'),
            Text('按 app-id 手动添加', '例如 kitty、firefox、mpv、org.gnome.Nautilus；回车添加', lambda: st['app_id'], add_rule, '输入 app-id 后回车'),
        ),
        Section('已配置的窗口规则', '每条改动都会通过 niri validate 校验，校验不通过自动回滚'),
        rules_holder,
    )


# ================================================================== 4. Lock Screen
LOCK_FORMATS = [
    ('%H:%M', '24 小时（23:05）'),
    ('%H:%M:%S', '24 小时带秒（23:05:42）'),
    ('%I:%M %p', '12 小时（11:05 PM）'),
    ('custom', '自定义 strftime…'),
]


def page_lock(app):
    is_wall = lambda: B.ncfg_get('lockscreen.bg_source', 'wallpaper') != 'solid'
    is_solid = lambda: B.ncfg_get('lockscreen.bg_source', 'wallpaper') == 'solid'
    known_fmts = {'%H:%M', '%H:%M:%S', '%I:%M %p'}

    def fmt_get():
        v = B.ncfg_get('lockscreen.clock_format', '%H:%M')
        return v if v in known_fmts else 'custom'

    def fmt_set(v):
        if v == 'custom':
            return True
        return B.ncfg_set('lockscreen.clock_format', v)

    def test_lock():
        try:
            subprocess.Popen([str(B.ROOT / 'bin/archipel-lock')], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            app.toast('正在启动锁屏…')
        except OSError:
            app.toast('无法启动 archipel-lock')

    return Page(
        '锁屏',
        Section('背景与模糊', '修改模糊度或亮度后，后台会话服务会在 1 秒内重新生成锁屏底图'),
        Group(
            Seg('锁屏背景来源', None, [('wallpaper', '当前壁纸（模糊）'), ('solid', '纯色背景')], *C('lockscreen.bg_source', 'wallpaper'), 'wallpaper'),
            Step('壁纸模糊强度', '0 为不模糊', 0, 36, *C('lockscreen.blur', 14), 14, step=2, suffix=' px').when(is_wall),
            Step('壁纸亮度', '数值越低越暗，时间文字越醒目', 15, 100, *C('lockscreen.brightness', 72), 72, step=5, suffix='%').when(is_wall),
            ColorPick(
                '纯色背景色', '纯色模式下使用的锁屏底色',
                lambda: B.ncfg_get('lockscreen.bg_color', '#0e0f16'),
                lambda v: B.ncfg_set('lockscreen.bg_color', v or '#0e0f16'),
                preview=lambda: B.ncfg_get('lockscreen.bg_color', '#0e0f16'),
                reset=lambda: B.ncfg_set('lockscreen.bg_color', '#0e0f16'),
                pick=TE.pick_screen_color,
            ).when(is_solid),
        ),
        Section('时钟与信息', '控制 hyprlock 界面上的时间字号、格式、欢迎语和提示词'),
        Group(
            Choice('时钟格式', None, LOCK_FORMATS, fmt_get, fmt_set, '%H:%M'),
            Text('自定义时间格式', '标准 strftime 语法，如 %H:%M · %a', *C('lockscreen.clock_format', '%H:%M'), '%H:%M').when(lambda: fmt_get() == 'custom'),
            Step('时钟字号', None, 48, 160, *C('lockscreen.clock_size', 96), 96, step=4, suffix=' px'),
            Switch('显示日期与星期', None, *C('lockscreen.show_date', True), True),
            Switch('显示键盘布局提示', None, *C('lockscreen.show_layout', True), True),
            Text('欢迎语 / 签名', '显示在密码框上方，留空不显示', *C('lockscreen.greeting', ''), '例如：欢迎回来'),
            Text('密码框占位提示', None, *C('lockscreen.placeholder', '输入密码'), '输入密码'),
        ),
        Section('行为与预览', '自动锁屏与空闲时长在「输入与电源 → 电源与电池」中设置'),
        Group(
            Switch('睡眠前自动锁屏', '合盖或手动睡眠前锁定屏幕', *C('lockscreen.lock_before_suspend', True), True),
            Button('立即测试锁屏', '会直接进入锁屏界面，输入登录密码解锁', '锁屏预览', test_lock),
        ),
    )


# ================================================================== 5. Keybinds (Shortcuts)
BIND_TEMPLATES = [
    ('archipel launch', '打开启动器', False),
    ('archipel say', '打开一句话 AI', False),
    ('archipel settings', '打开桌面设置', False),
    ('archipel toggle', '显示/隐藏顶栏', False),
    ('archipel-screenshot', '区域截图并标注', False),
    ('archipel record', '开始/停止录屏', False),
    ('archipel pick', '屏幕取色', False),
    ('archipel-lock', '立即锁屏', False),
    ('toggle-overview', '切换工作区总览 (niri)', True),
    ('close-window', '关闭当前窗口 (niri)', True),
    ('toggle-window-floating', '切换窗口浮动 (niri)', True),
    ('maximize-column', '最大化当前列 (niri)', True),
    ('fullscreen-window', '全屏当前窗口 (niri)', True),
    ('custom', '自定义 Shell 命令…', False),
]


def _classify_bind(item):
    t = (item['combo'] + ' ' + item['action'] + ' ' + item['title']).lower()
    if any(k in t for k in ('xf86', 'volume', 'brightness', 'playerctl', 'wpctl', 'audio', 'mic')):
        return '媒体与硬件'
    if any(k in t for k in ('archipel', 'screenshot', 'lock', 'launch', 'qingyin', 'dropover', 'kitty', 'nautilus', 'chrome', 'spawn')):
        return '桌面与应用'
    if any(k in t for k in ('workspace', 'overview', 'monitor')):
        return '工作区与显示器'
    if any(k in t for k in ('column', 'window', 'focus', 'move', 'consume', 'expel', 'floating', 'fullscreen', 'maximize', 'close', 'width', 'height')):
        return '窗口与列排版'
    return '其他快捷键'


def page_shortcuts(app):
    st = {'combo': '', 'tpl': 'archipel launch', 'cmd': '', 'title': ''}
    custom_g = Group()
    all_groups = {}

    def rebuild():
        cb = B.niri_custom_binds()
        if cb:
            crows = []
            for combo, spec in cb.items():
                desc = spec.get('title') or spec.get('action') or spec.get('cmd') or ''
                sub = '%s' % (spec.get('action') or spec.get('cmd') or '')

                def rm(k=combo):
                    def go():
                        ok = B.niri_bind_delete(k)
                        rebuild()
                        app.toast(('已删除快捷键 %s' % k) if ok else '删除失败')
                    return go
                crows.append(Item(combo + (' · ' + desc if desc and desc != sub else ''), sub, None, [('删除', rm(), False)]))
            custom_g.rows = crows
        else:
            custom_g.rows = [Info('还没有在设置里添加自定义快捷键。添加的绑定会写入 desk-appearance.kdl 并自动覆盖同名组合键。', 50)]

        buckets = {'桌面与应用': [], '窗口与列排版': [], '工作区与显示器': [], '媒体与硬件': [], '其他快捷键': []}
        for b in B.niri_binds_all():
            buckets[_classify_bind(b)].append(b)
        for cat, g in all_groups.items():
            items = buckets.get(cat) or []
            g.rows = [
                Item(
                    b['combo'] + ('  [自定义]' if b['custom'] else ''),
                    (b['title'] + ' · ' + b['action']) if b['title'] else b['action'],
                )
                for b in items[:40]
            ] or [Info('无条目', 38)]
        app.request_draw()

    def add_bind():
        combo = st['combo'].strip()
        if not combo:
            return app.toast('请先填写按键组合，例如 Mod+Shift+T')
        tpl = st['tpl']
        meta = next((x for x in BIND_TEMPLATES if x[0] == tpl), None)
        if tpl == 'custom':
            cmd = st['cmd'].strip()
            if not cmd:
                return app.toast('请先填写要运行的命令')
            ok = B.niri_bind_set(combo, cmd=cmd, title=st['title'] or cmd[:24])
        elif meta and meta[2]:
            ok = B.niri_bind_set(combo, action=tpl, title=st['title'] or meta[1])
        else:
            ok = B.niri_bind_set(combo, cmd=tpl, title=st['title'] or (meta[1] if meta else tpl))
        if ok:
            st['combo'] = ''
            combo_row.value = ''
            rebuild()
            app.toast('快捷键 %s 已生效' % combo)
        else:
            app.toast('niri 校验未通过：请检查按键名格式（如 Mod+Shift+F）')

    combo_row = Text('按键组合', 'XKB 按键名，如 Mod+Shift+K、Super+Alt+W', lambda: st['combo'], lambda v: (st.__setitem__('combo', v), None)[1], 'Mod+Shift+…')
    tpl_row = Choice('触发动作', None, [(k, l) for k, l, _a in BIND_TEMPLATES], lambda: st['tpl'], lambda v: (st.__setitem__('tpl', v), True)[1], 'archipel launch')
    cmd_row = Text('自定义命令', '由 sh -c 执行，支持管道与参数', lambda: st['cmd'], lambda v: (st.__setitem__('cmd', v), None)[1], '例如 kitty -e btop').when(lambda: st['tpl'] == 'custom')
    title_row = Text('说明文字（可选）', '显示在 niri 快捷键浮层中的名称', lambda: st['title'], lambda v: (st.__setitem__('title', v), None)[1], '自动')

    for cat in ('桌面与应用', '窗口与列排版', '工作区与显示器', '媒体与硬件', '其他快捷键'):
        all_groups[cat] = Group()
    rebuild()

    sections = []
    for cat, g in all_groups.items():
        sections += [Section(cat), g]

    return Page(
        '快捷键',
        Section('添加或覆盖快捷键', '写入 desk-appearance.kdl 并由 niri validate 实时校验；与原配置同键位时自动覆盖'),
        Group(
            combo_row,
            tpl_row,
            cmd_row,
            title_row,
            Button('保存快捷键', '立即热重载生效，不会破坏原有 config.kdl', '添加 / 覆盖', add_bind),
        ),
        Section('自定义快捷键列表'),
        custom_g,
        *sections,
    )


# ================================================================== 6. Profiles, Export/Import & Backups
def page_presets(app):
    st = {'name': '', 'import_path': ''}
    prof_g = Group()
    bak_g = Group()

    def reload_all():
        # Clear cached pages so newly applied profile/backup shows fresh values on revisit
        for k in list(app.pages):
            if k != 'presets':
                app.pages.pop(k, None)
        rebuild()

    def save_cur():
        nm = st['name'].strip() or time.strftime('方案 %m-%d %H:%M')
        B.profile_save(nm)
        st['name'] = ''
        name_row.value = ''
        rebuild()
        app.toast('已保存方案「%s」' % nm)

    def do_export():
        out = B.profile_export()
        if out:
            try:
                p = subprocess.Popen(['wl-copy'], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                p.stdin.write(out.encode())
                p.stdin.close()
            except OSError:
                pass
            app.toast('已导出到 %s（路径已复制）' % Path(out).name)
        else:
            app.toast('导出失败')

    def do_import(path):
        path = (path or '').strip()
        if not path:
            return None
        ok = B.profile_import(path)
        if ok:
            GLib.idle_add(reload_all)
            GLib.idle_add(app.toast, '配置包已导入并生效')
        else:
            GLib.idle_add(app.toast, '导入失败：文件不存在或格式错误')
        return None

    def rebuild():
        profs = B.profiles_list()
        if profs:
            prows = []
            for p in profs:
                sub = '%s · 顶栏 %s · 风格 %s' % (p['saved_at'], p['face'], p['style'])

                def use(pid=p['id'], nm=p['name']):
                    def go():
                        ok = B.profile_apply(pid)
                        reload_all()
                        app.toast(('已切换到方案「%s」' % nm) if ok else '应用失败')
                    return go

                def upd(nm=p['name']):
                    def go():
                        B.profile_save(nm)
                        rebuild()
                        app.toast('已用当前设置更新「%s」' % nm)
                    return go

                def rm(pid=p['id'], nm=p['name']):
                    def go():
                        B.profile_delete(pid)
                        rebuild()
                        app.toast('已删除方案「%s」' % nm)
                    return go

                prows.append(Item(p['name'], sub, None, [('应用', use(), True), ('更新', upd(), False), ('删除', rm(), False)]))
            prof_g.rows = prows
        else:
            prof_g.rows = [Info('还没有保存过配置方案。在上面起个名字点「保存」，就能随时在多套风格之间一键切换。', 50)]

        baks = B.backups_list()
        if baks:
            brows = []
            for b in baks:
                def restore(bid=b['id']):
                    def go():
                        ok = B.backup_restore(bid)
                        reload_all()
                        app.toast(('已回滚到 %s' % bid) if ok else '回滚失败')
                    return go
                brows.append(Item(b['id'], '包含：' + '、'.join(b['files']), None, [('回滚', restore(), False)]))
            bak_g.rows = brows
        else:
            bak_g.rows = [Info('还没有自动备份快照。修改设置时会自动留存备份。', 44)]
        app.request_draw()

    def do_reset(kind, label):
        def go():
            B.reset_section(kind)
            reload_all()
            app.toast('%s 已恢复默认' % label)
        return go

    name_row = Text('新方案名称', '包含外观、色盘、顶栏布局、组件、窗口与规则的全部设置', lambda: st['name'], lambda v: (st.__setitem__('name', v), None)[1], '如：极简办公 / 夜色赛博')
    rebuild()

    return Page(
        '配置方案与备份',
        Section('保存当前桌面方案', '像 Noctalia Profiles / DMS Presets 一样一键保存与切换整套桌面配置'),
        Group(
            name_row,
            Button('保存当前配置为方案', '存入 ~/.config/archipel/profiles/', '保存方案', save_cur),
        ),
        Section('已保存的方案'),
        prof_g,
        Section('导入与导出', '用于换机迁移或分享给他人'),
        Group(
            Button('导出完整配置包', '导出为 JSON 文件放到主目录并复制路径', '一键导出', do_export),
            Text('导入配置包', '输入 JSON 文件路径（支持 ~/ 开头），按回车导入', lambda: st['import_path'], do_import, '~/Archipel-Config-….json'),
        ),
        Section('自动备份快照', '每次会话首次修改配置前自动保存的快照（~/.local/state/archipel/backups）'),
        bak_g,
        Section('分模块恢复默认与配置文件', '只重置选定板块，不影响其他设置'),
        Group(
            Button('恢复主题与配色默认', None, '重置', do_reset('theme', '主题与配色')),
            Button('恢复通知设置默认', None, '重置', do_reset('notifications', '通知设置')),
            Button('恢复程序坞默认', None, '重置', do_reset('dock', '程序坞')),
            Button('恢复启动器默认', None, '重置', do_reset('launcher', '启动器')),
            Button('恢复锁屏设置默认', None, '重置', do_reset('lockscreen', '锁屏设置')),
            Button('打开配置目录', '~/.config/archipel', '打开文件夹', lambda: B.open_path(B.HOUSE)),
            Button('编辑手写 config.toml', '手写配置优先于桌面设置，适合极客微调', '打开文件', lambda: B.open_path(B.HOUSE / 'config.toml')),
            Button('重启顶栏', '当切换后台服务或大幅调整布局后可手动刷新', '重启', lambda: (B.restart_component('bar'), app.toast('正在重启顶栏…'))[1]),
        ),
    )
