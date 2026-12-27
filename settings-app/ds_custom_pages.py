"""High-customization pages for Archipel Desk Settings (Noctalia / DMS style):
Theme & Palette Studio, Multi-monitor Layout, Unified Window Rules, Lock Screen,
Interactive Keybinds Recorder, Profiles & Backups, and Live Services & Diagnostics.
"""
import subprocess
import threading
import time
from pathlib import Path

from gi.repository import GLib

import backend as B
import sysb as S
import theme_engine as TE
from ds_ui import (
    Button, Choice, ColorPick, Group, Health, Info, Item, KeyBind, Page,
    PaletteCards, Section, Seg, Step, Switch, Text,
)


def C(path, default=None):
    return (lambda: B.ncfg_get(path, default)), (lambda v: B.ncfg_set(path, v))


# ================================================================== 1. Theme & Palette Studio
def page_theme(app):
    color_rows = {}

    def refresh_rows():
        for k, row in color_rows.items():
            row.value = TE.custom_color_get(k, '')
        pal_cards.value = TE.current_palette_id()
        app.request_draw()

    def apply_pal(pid):
        ok = TE.apply_palette(pid)
        if ok:
            GLib.idle_add(refresh_rows)
        return ok

    def wall_source_sub():
        _img, kind = TE.active_wallpaper_image()
        if kind == 'we':
            return '当前正在播放 Wallpaper Engine，将从动态壁纸预览图提取主色'
        if kind == 'static':
            return '使用 Oklab 色彩空间从当前静态壁纸提取主色'
        return '尚未设置壁纸，请先在「壁纸」中选一张'

    def extract_wall():
        app.toast('正在从当前壁纸提取配色…')

        def work():
            hx = TE.extract_wallpaper_palette()

            def done():
                if hx:
                    refresh_rows()
                    app.toast('已生成壁纸配色 %s' % hx.upper())
                else:
                    app.toast('未找到可用壁纸图，先在「壁纸」里选一张')
                return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()

    def reset_colors():
        B.ncfg_set('colors', {})
        B.json_set(TE.STYLE_FILE, 'accent', 'auto')
        refresh_rows()
        app.toast('已清除自定义色号，回到当前色盘')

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
        '主题与色盘',
        Section('深浅模式', '统一控制应用窗口与 Archipel 桌面明暗；也可在首页磁贴一键切换'),
        Group(
            Seg('外观模式', '立即切换系统窗口与桌面明暗', [('dark', '深色'), ('light', '浅色')],
                TE.system_scheme_get, TE.system_scheme_set, 'dark'),
            Switch('同步系统与应用窗口', '同时切换 GNOME / GTK3 / GTK4 与 Qt 应用深浅色', *C('theme.sync_system', True), True),
            Switch('强调色同步到 niri 聚焦描边', '换色盘、取色或改强调色时联动窗口聚焦边框', *C('theme.sync_niri_accent', False), False),
            Seg('自动切换深浅色', '按所在城市日出日落或指定时刻自动切换',
                [('off', '关闭'), ('sun', '日出日落'), ('custom', '定时')],
                *C('theme.schedule', 'off'), 'off'),
            Text('浅色开始时间', '24 小时制，如 07:00', *C('theme.light_at', '07:00'), '07:00').when(sched_custom),
            Text('深色开始时间', '24 小时制，如 19:00', *C('theme.dark_at', '19:00'), '19:00').when(sched_custom),
        ),
        Section('预设色盘库', '点击卡片立即切换整套明暗色盘（兼容 Noctalia palette.json）'),
        Group(pal_cards, card=False),
        Section('壁纸取色', '自动提取当前画面主色并生成协调的明暗色盘'),
        Group(
            Button('从当前壁纸生成色盘', wall_source_sub(), '立即取色', extract_wall),
            Switch('切换静态壁纸时自动取色', '包含幻灯片自动换图时自动更新色盘', *C('theme.auto_wallpaper', False), False),
            Switch('深色时保持 OLED 纯黑底', '只更换强调色与点缀色，底色保持纯黑', *C('theme.keep_pure_black', False), False),
        ),
        Section('自定义 HEX 色板', '点击色号输入 #RRGGBB（失焦或回车自动生效），或点「吸管」从屏幕取色'),
        Group(
            hex_row('accent', '强调色 (Accent)', '全局唯一强调色：选中态、开关、进度条与 Material 种子色'),
            hex_row('text', '主文字色 (Text)', '顶栏、卡片与弹出岛的文字颜色'),
            hex_row('surface', '表面 / 胶囊底色 (Surface)', '顶栏胶囊与连体黑底颜色'),
            hex_row('bg', '面板 / 岛背景色 (Background)', '通知卡片与弹出岛的面板底色'),
            hex_row('error', '警示 / 错误色 (Error)', '紧急通知、倒计时结束与警告标记'),
            Button('恢复色盘默认颜色', '清空上面的全部手写 HEX 覆盖', '全部恢复', reset_colors),
        ),
        on_sync=refresh_rows,
    )


# ================================================================== 2. Multi-monitor Bar Layout
MON_LAYOUTS = [
    ('default', '跟随全局默认'),
    ('minimal', '精简（时钟 + 状态）'),
    ('center_only', '仅中间（时钟 + 窗口与工作区）'),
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
                Button('设置此屏幕的独立壁纸', '前往「外观与主题 → 静态壁纸」按屏幕选择壁纸', '选壁纸', lambda: app.go('wallpaper')),
            ),
        ]

    return Page(
        '多屏布局',
        *mon_items,
        Group(Info('如需调整分辨率、刷新率、缩放和屏幕相对位置，请前往「声音与显示 → 显示与夜间模式」。', 46), card=False),
    )


# ================================================================== 3. Unified Window Rules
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
        st['app_id'] = ''
        GLib.idle_add(rebuild)
        GLib.idle_add(app.toast, ('已为 %s 添加窗口规则' % app_id) if ok else 'niri 校验失败，已回滚')
        return None

    def del_rule(app_id):
        def go():
            ok = B.niri_rule_delete(app_id)
            rebuild()
            app.toast(('已删除 %s 的规则' % app_id) if ok else '删除失败')
        return go

    def set_field(app_id, key):
        return lambda v: B.niri_rule_set(app_id, key, v)

    def rebuild():
        rules = B.niri_rules()
        rows = []
        if not rules:
            rows = [Info('还没有按应用自定义的窗口规则。从上面选一个正在运行的应用，或直接输入 app-id 添加。', 52)]
        else:
            for aid, _r in rules.items():
                name = B.app_name(aid)
                head = ('%s · %s' % (name, aid)) if name != aid else aid
                rows.append(Item(head, '写入 desk-appearance.kdl 并经 niri validate 校验', None, [('删除规则', del_rule(aid), False)]))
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
                    '单独不透明度', '100% 为跟随全局；看视频/修图可单独设成 100%', 30, 100,
                    lambda a=aid: int(B.niri_rules().get(a, {}).get('opacity', 100)),
                    lambda v, a=aid: B.niri_rule_set(a, 'opacity', None if v >= 100 else int(v)),
                    100, step=5, fmt=lambda v: '%d%%' % v if v < 100 else '跟随全局',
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
        Section('添加应用规则', '统一管理单个应用的浮动、列宽、模糊、圆角、透明度与隐私隐藏（单一入口，无规则冲突）'),
        Group(
            Choice('从正在运行的窗口添加', '选中后创建规则，随后可在下方按需调节各项属性', open_choices, lambda: None, add_rule, None, '选择窗口'),
            Text('按 app-id 手动添加', '如 kitty、firefox、mpv、org.gnome.Nautilus；回车添加', lambda: st['app_id'], add_rule, '输入 app-id 后回车'),
        ),
        Section('已配置的窗口规则', '每次修改自动经 niri validate 校验，不通过自动回滚'),
        rules_holder,
        on_sync=rebuild,
    )


# ================================================================== 4. Lock Screen
LOCK_STYLES = [
    ('grok', 'Grok Bot 守门小队'),
    ('zihui', '字绘锁屏（动态字画）'),
    ('hyprlock', '经典极简（Hyprlock）'),
]

LOCK_FORMATS = [
    ('%H:%M', '24 小时（23:05）'),
    ('%H:%M:%S', '24 小时带秒（23:05:42）'),
    ('%I:%M %p', '12 小时（11:05 PM）'),
    ('custom', '自定义 strftime…'),
]


def page_lock(app):
    cur_style = lambda: str(B.ncfg_get('lockscreen.style', 'grok') or 'grok')
    is_grok = lambda: cur_style() == 'grok'
    is_zihui = lambda: cur_style() == 'zihui'
    is_hypr = lambda: cur_style() == 'hyprlock'
    uses_bg = lambda: cur_style() in ('grok', 'hyprlock')
    is_wall = lambda: uses_bg() and B.ncfg_get('lockscreen.bg_source', 'wallpaper') != 'solid'
    is_solid = lambda: uses_bg() and B.ncfg_get('lockscreen.bg_source', 'wallpaper') == 'solid'
    known_fmts = {'%H:%M', '%H:%M:%S', '%I:%M %p'}

    def fmt_get():
        v = B.ncfg_get('lockscreen.clock_format', '%H:%M')
        return v if v in known_fmts else 'custom'

    def fmt_set(v):
        if v == 'custom':
            return True
        return B.ncfg_set('lockscreen.clock_format', v)

    def preview_lock():
        st = cur_style()
        if st == 'hyprlock':
            test_lock()
            return
        try:
            subprocess.Popen([str(B.ROOT / 'bin/archipel-lock'), '--preview', st], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            app.toast('正在打开锁屏预览（按 Esc 退出）…')
        except OSError:
            app.toast('无法启动锁屏预览')

    def test_lock():
        try:
            subprocess.Popen([str(B.ROOT / 'bin/archipel-lock')], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            app.toast('正在进入锁屏…')
        except OSError:
            app.toast('无法启动 archipel-lock')

    return Page(
        '锁屏',
        Section('锁屏风格', '原生锁屏基于 Gtk4SessionLock + PAM，异常时自动无缝回退 swaylock 兜底'),
        Group(
            Choice('锁屏界面风格', '切换后立即生效，点下方「安全预览」可免锁屏直接体验', LOCK_STYLES, *C('lockscreen.style', 'grok'), 'grok'),
        ),
        Section('Grok Bot 守门小队', '小队成员趴在毛玻璃密码框上实时值守，输入密码时捂眼回避，输错会摇头震惊').when(is_grok),
        Group(
            Step('守门员数量上限', '居中主 Bot + 两侧按活跃度排布的成员', 1, 9, *C('lockscreen.grok_squad_max', 7), 7, step=1, suffix=' 位'),
            Switch('输入密码时捂眼防偷看', '打字时波浪式捂眼，偶有一位悄悄偷看', *C('lockscreen.grok_cover_eyes', True), True),
            Switch('显示锁屏音乐卡片', '播放音乐时在左下角显示封面、进度条与切歌按钮', *C('lockscreen.grok_show_media', True), True),
            Switch('显示实时天气', '在日期旁显示当前天气与气温', *C('lockscreen.grok_show_weather', True), True),
            Switch('显示下一条日程', '在时钟下方显示今日下个未完成日程', *C('lockscreen.grok_show_schedule', True), True),
        ).when(is_grok),
        Section('字绘锁屏选项', '两万五千个动态汉字绘出壁纸与你的一天；直接打字弹出密码框，Tab 切换画布').when(is_zihui),
        Group(
            Seg('默认字绘画布', None, [('wall', '当前壁纸'), ('cover', '专辑封面'), ('screen', '冻屏画面')], *C('lockscreen.zihui_source', 'wall'), 'wall'),
            Switch('音乐频谱律动', '播放音乐时字绘随音频频谱起伏发光', *C('lockscreen.zihui_spectrum', True), True),
            Switch('敲键文字涟漪', '每敲一个密码键从输入框向外扩散字浪涟漪', *C('lockscreen.zihui_key_ripple', True), True),
            Text('密码框占位提示', None, *C('lockscreen.placeholder', '输入密码'), '输入密码'),
        ).when(is_zihui),
        Section('背景与模糊', '修改模糊度或亮度后，后台会话服务会在 1 秒内重新生成锁屏底图').when(uses_bg),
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
        ).when(uses_bg),
        Section('时钟与信息', '控制锁屏界面的时间字号、格式、欢迎语和提示词').when(uses_bg),
        Group(
            Choice('时钟格式', None, LOCK_FORMATS, fmt_get, fmt_set, '%H:%M'),
            Text('自定义时间格式', '标准 strftime 语法，如 %H:%M · %a', *C('lockscreen.clock_format', '%H:%M'), '%H:%M').when(lambda: fmt_get() == 'custom'),
            Step('时钟字号', None, 48, 160, *C('lockscreen.clock_size', 96), 96, step=4, suffix=' px'),
            Switch('显示日期与星期', None, *C('lockscreen.show_date', True), True),
            Switch('显示键盘布局提示', None, *C('lockscreen.show_layout', True), True).when(is_hypr),
            Text('欢迎语 / 签名', '显示在密码框下方，留空则显示默认状态', *C('lockscreen.greeting', ''), '例如：欢迎回来'),
            Text('密码框占位提示', None, *C('lockscreen.placeholder', '输入密码'), '输入密码'),
        ).when(uses_bg),
        Section('预览与自动锁屏'),
        Group(
            Button('安全预览锁屏', '全屏演示当前原生锁屏，按 Esc 退出（输 wrong 可看摇头动画）', '安全预览', preview_lock).when(lambda: not is_hypr()),
            Button('立即测试锁屏', '直接进入真实锁屏界面，输入登录密码解锁', '立即锁屏', test_lock),
            Item('自动锁屏与睡眠前锁屏策略', '在「输入与电源 → 电源与电池」中统一管理', None,
                 [('去设置', lambda: app.go('power'), False)], on_click=lambda: app.go('power')),
        ),
    )


# ================================================================== 5. Interactive Keybinds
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

BIND_CATS = [
    ('desktop', '桌面与应用'),
    ('window', '窗口与列'),
    ('workspace', '工作区'),
    ('media', '媒体硬件'),
    ('all', '全部'),
]


def _classify_bind(item):
    t = (item['combo'] + ' ' + item['action'] + ' ' + item['title']).lower()
    if any(k in t for k in ('xf86', 'volume', 'brightness', 'playerctl', 'wpctl', 'audio', 'mic')):
        return 'media'
    if any(k in t for k in ('archipel', 'screenshot', 'lock', 'launch', 'qingyin', 'dropover', 'kitty', 'nautilus', 'chrome', 'spawn')):
        return 'desktop'
    if any(k in t for k in ('workspace', 'overview', 'monitor')):
        return 'workspace'
    if any(k in t for k in ('column', 'window', 'focus', 'move', 'consume', 'expel', 'floating', 'fullscreen', 'maximize', 'close', 'width', 'height')):
        return 'window'
    return 'desktop'


def page_shortcuts(app):
    st = {'combo': '', 'tpl': 'archipel launch', 'cmd': '', 'title': '', 'cat': 'desktop'}
    custom_g = Group()
    list_g = Group()
    page_ref = [None]

    def load_into_editor(b):
        st['combo'] = b['combo']
        st['title'] = b['title']
        act = b['action']
        known = {k for k, _l, _a in BIND_TEMPLATES if k != 'custom'}
        if act in known:
            st['tpl'] = act
            st['cmd'] = ''
        else:
            st['tpl'] = 'custom'
            st['cmd'] = act
        combo_row.value = st['combo']
        tpl_row.value = st['tpl']
        cmd_row.value = st['cmd']
        title_row.value = st['title']
        if page_ref[0] is not None:
            page_ref[0].target = 0.0
        app.toast('已载入 %s，改好按键或动作后点「添加 / 覆盖」' % b['combo'])
        app.request_draw()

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

                def ed(k=combo, sp=spec):
                    return lambda: load_into_editor(dict(combo=k, title=sp.get('title') or '', action=sp.get('action') or sp.get('cmd') or ''))

                crows.append(Item(combo + (' · ' + desc if desc and desc != sub else ''), sub, None, [('编辑', ed(), False), ('删除', rm(), False)]))
            custom_g.rows = crows
        else:
            custom_g.rows = [Info('还没有在设置里添加自定义快捷键。点上方「录制按键」或从下方列表点「编辑」即可覆盖任意快捷键。', 50)]

        all_b = B.niri_binds_all()
        shown = all_b if st['cat'] == 'all' else [b for b in all_b if _classify_bind(b) == st['cat']]
        list_g.rows = [
            Item(
                b['combo'] + ('  [已覆盖]' if b['custom'] else ''),
                (b['title'] + ' · ' + b['action']) if b['title'] else b['action'],
                None,
                [('编辑', lambda b=b: load_into_editor(b), False)],
            )
            for b in shown[:80]
        ] or [Info('该分类下暂无快捷键', 40)]
        app.request_draw()

    def add_bind():
        combo = st['combo'].strip()
        if not combo:
            return app.toast('请先录制或输入按键组合（如 Mod+Shift+T）')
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

    def set_cat(v):
        st['cat'] = v
        GLib.idle_add(rebuild)
        return None

    combo_row = KeyBind('按键组合', '点「录制按键」直接按键盘，或点输入框手动输入 XKB 键名', lambda: st['combo'], lambda v: st.__setitem__('combo', v))
    tpl_row = Choice('触发动作', None, [(k, l) for k, l, _a in BIND_TEMPLATES], lambda: st['tpl'], lambda v: (st.__setitem__('tpl', v), None)[1], 'archipel launch')
    cmd_row = Text('自定义命令', '由 sh -c 执行，支持管道与参数', lambda: st['cmd'], lambda v: st.__setitem__('cmd', v), '例如 kitty -e btop', instant=True).when(lambda: st['tpl'] == 'custom')
    title_row = Text('说明文字（可选）', '显示在 niri 快捷键浮层中的名称', lambda: st['title'], lambda v: st.__setitem__('title', v), '自动', instant=True)

    rebuild()
    pg = Page(
        '快捷键',
        Section('添加或覆盖快捷键', '支持直接按键录制；写入 desk-appearance.kdl 并经 niri validate 校验热生效'),
        Group(
            combo_row,
            tpl_row,
            cmd_row,
            title_row,
            Button('保存快捷键', '同键位自动覆盖原配置，不破坏 config.kdl', '添加 / 覆盖', add_bind),
        ),
        Section('已添加的自定义快捷键'),
        custom_g,
        Section('当前生效的全部快捷键', '点任意一条右侧的「编辑」可快速载入上方改绑'),
        Group(Seg('按分类筛选', None, BIND_CATS, lambda: st['cat'], set_cat, 'desktop')),
        list_g,
        on_sync=rebuild,
    )
    page_ref[0] = pg
    return pg


# ================================================================== 6. Profiles, Export/Import & Backups
def page_presets(app):
    st = {'name': '', 'import_path': ''}
    prof_g = Group()
    bak_g = Group()

    def reload_all():
        for k, pg in list(app.pages.items()):
            if k != 'presets':
                pg.sync()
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
            prof_g.rows = [Info('还没有保存过配置方案。在上面起个名字直接点「保存方案」即可（不用按回车）。', 50)]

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

    name_row = Text('新方案名称', '包含外观、色盘、顶栏布局、组件、窗口与规则的全部设置', lambda: st['name'], lambda v: st.__setitem__('name', v), '如：极简办公 / 夜色赛博', instant=True)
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
        Section('分模块重置与配置文件', '只重置选定板块，不影响其他设置'),
        Group(
            Button('恢复主题与配色默认', None, '重置', do_reset('theme', '主题与配色')),
            Button('恢复通知设置默认', None, '重置', do_reset('notifications', '通知设置')),
            Button('恢复程序坞默认', None, '重置', do_reset('dock', '程序坞')),
            Button('恢复启动器默认', None, '重置', do_reset('launcher', '启动器')),
            Button('恢复锁屏设置默认', None, '重置', do_reset('lockscreen', '锁屏设置')),
            Button('打开配置目录', '~/.config/archipel', '打开文件夹', lambda: B.open_path(B.HOUSE)),
            Button('编辑手写 config.toml', '手写配置优先于桌面设置，适合极客微调', '打开文件', lambda: B.open_path(B.HOUSE / 'config.toml')),
        ),
        on_sync=rebuild,
    )


# ================================================================== 7. Live Services & Component Health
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


def page_services(app):
    rows = {}

    def restart(row):
        row.busy = True
        row.state, row.detail = 'checking', '正在重启…'
        app.request_draw()

        def work():
            B.restart_component(row.comp['id'])
            time.sleep(3.5)
            row.busy = False
            refresh()
            GLib.idle_add(app.toast, '%s 已重启' % row.comp['name'])
        threading.Thread(target=work, daemon=True).start()

    def refresh():
        h = B.health()
        for cid, row in rows.items():
            if not row.busy:
                row.state, row.detail = h.get(cid, ('warn', '未知'))
        app.request_draw()

    for c in B.COMPONENTS:
        rows[c['id']] = Health(c, restart)

    def loop():
        while not app.closing:
            try:
                if app.flat[app.cur][0] == 'services' and not app.searching:
                    refresh()
            except Exception:
                pass
            time.sleep(2)
    threading.Thread(target=loop, daemon=True).start()
    threading.Thread(target=refresh, daemon=True).start()

    WD = Path.home() / '.local/state/archipel-watchdog'

    def watchdog_text():
        import json
        try:
            st = json.loads((WD / 'status.json').read_text())
        except (OSError, ValueError):
            return '自动恢复没有运行（archipel-watchdog 服务未启动）。'
        if time.time() - st.get('t', 0) > 30:
            return '自动恢复好像停了：最近 30 秒没有检查。'
        try:
            lines = [l for l in (WD / 'log.txt').read_text().splitlines() if ' restarting ' in l or 'recycling' in l]
        except OSError:
            lines = []
        today = time.strftime('%Y-%m-%d')
        n = sum(1 for l in lines if l.startswith(today))
        last = ''
        if lines:
            l = lines[-1]
            who = l.split(' restarting ')[1].split(':')[0] if ' restarting ' in l else 'notifd'
            name = next((c['name'] for c in B.COMPONENTS if c['id'] == who), who)
            last = '；最近一次：%s %s' % (l[5:16], name)
        return '自动恢复已开启：组件异常 10 秒内自动重启。今天自动重启 %d 次%s。' % (n, last)

    def toggle_svc(key):
        def fn(v):
            ok = B.ncfg_set('services.' + key, bool(v))
            if ok and key == 'notifications' and not v:
                B.restart_component('notifd')
            return ok
        return fn

    svc_rows = [
        Switch(title, desc, lambda k=key: B.ncfg_get('services.' + k, True), toggle_svc(key), True)
        for key, title, desc in SERVICE_META
    ]

    return Page(
        '服务与状态',
        Section('栏上组件运行状态', '每 2 秒自动检测；异常的组件点右侧「重启」即可恢复'),
        Group(Info(watchdog_text, 50)),
        Group(*rows.values()),
        Section('后台服务热开关', '不需要的服务可单独关闭；支持在顶栏运行时实时启停'),
        Group(*svc_rows),
    )
