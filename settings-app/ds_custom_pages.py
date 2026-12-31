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
    BindRow, Button, Choice, ColorPick, FilterRow, FoldGroup, Group, Health, Info,
    Item, KeyBind, Page, PaletteCards, Section, Seg, Step, StyleCards, Swatches,
    Switch, Text,
)


def C(path, default=None):
    return (lambda: B.ncfg_get(path, default)), (lambda v: B.ncfg_set(path, v))


ACCENTS = [
    ('auto', None), ('#3584E4', (.21, .52, .89)), ('#8B5CF6', (.55, .36, .96)), ('#E66AA3', (.9, .42, .64)),
    ('#E5484D', (.9, .28, .3)), ('#F08C3A', (.94, .55, .23)), ('#2EB67D', (.18, .71, .49)), ('#1FA8A8', (.12, .66, .66)),
]


# ================================================================== 1. Unified Theme, Style & Palette Studio
def page_theme(app):
    color_rows = {}
    styled = lambda *names: (lambda: B.json_get(TE.STYLE_FILE, 'style', 'black') in names)

    def refresh_rows():
        for k, row in color_rows.items():
            row.value = TE.custom_color_get(k, '')
        pal_cards.value = TE.current_palette_id()
        accent_sw.value = get_accent()
        app.request_draw()

    def apply_pal(pid):
        ok = TE.apply_palette(pid)
        if ok:
            GLib.idle_add(refresh_rows)
        return ok

    def get_accent():
        v = TE.custom_color_get('accent', '')
        if v:
            return v.upper()
        st_a = B.json_get(TE.STYLE_FILE, 'accent', 'auto')
        return st_a.upper() if isinstance(st_a, str) and st_a.startswith('#') else 'auto'

    def set_accent(v):
        ok = TE.custom_color_set('accent', '' if v == 'auto' else v)
        if ok:
            GLib.idle_add(refresh_rows)
        return ok

    def set_style(v):
        ok = B.json_set(TE.STYLE_FILE, 'style', v)
        if TE.part_style_get('bar') == 'auto':
            B.ncfg_set('bar.default.capsule_opacity', .5 if v == 'liquid' else 1.0)
        return ok

    def reset_part_styles():
        TE.part_style_reset_all()
        app.toast('各区域材质已恢复跟随全局')
        GLib.idle_add(app.request_draw)

    def set_window(v):
        ok = B.ncfg_set('settings.window', v)
        if ok:
            GLib.timeout_add(450, app.reopen)
        return ok

    def wall_source_sub():
        _img, kind = TE.active_wallpaper_image()
        if kind == 'we':
            return '当前正在播放动态壁纸，将从其封面图提取主色'
        if kind == 'static':
            return '从当前静态壁纸自动提取协调的明暗色盘'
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
    accent_sw = Swatches('强调色', '第一个是跟随当前色盘', ACCENTS, get_accent, set_accent, 'auto')
    sched_custom = lambda: B.ncfg_get('theme.schedule', 'off') == 'custom'
    hex_fold = FoldGroup(
        '自定义 HEX 色板微调',
        hex_row('accent', '强调色 (Accent)', '选中态、开关、进度条与 Material 种子色'),
        hex_row('text', '主文字色 (Text)', '顶栏、卡片与弹出岛的文字颜色'),
        hex_row('surface', '表面 / 胶囊底色 (Surface)', '顶栏胶囊与连体底面颜色'),
        hex_row('bg', '面板 / 岛背景色 (Background)', '通知卡片与弹出岛背景颜色'),
        hex_row('error', '警示 / 错误色 (Error)', '紧急通知、倒计时结束与警告标记'),
        Button('恢复色盘默认颜色', '清空上面的全部手写 HEX 覆盖', '全部恢复', reset_colors),
        sub='点击展开 5 通道独立配色，支持屏幕吸管取色',
        dots=lambda: [TE.effective_color(k) for k in ('accent', 'text', 'surface', 'bg', 'error')],
        open=False,
    )

    return Page(
        '主题与风格',
        Section('深浅模式与布局', '可分别控制应用窗口、浮岛弹窗与顶栏明暗；顶栏深浅在「顶栏 → 样式与外观」'),
        Group(
            Seg('外观模式', '立即切换系统窗口与桌面默认明暗', [('dark', '深色'), ('light', '浅色')],
                TE.system_scheme_get, TE.system_scheme_set, 'dark'),
            Seg('浮岛与弹窗深浅', '单独控制音量/亮度弹窗、程序坞、启动器、菜单、通知与密码框',
                [('auto', '跟随外观'), ('bar', '跟随顶栏'), ('dark', '深色'), ('light', '浅色')],
                *C('theme.island_tone', 'auto'), 'auto'),
            Seg('桌面形态', '画框：隐藏顶栏，屏幕边缘亮起细光，各组件从边缘弹出', [('bar', '顶栏'), ('frame', '画框')],
                lambda: 'frame' if B.ncfg_get('frame.enabled', False) else 'bar', lambda v: B.ncfg_set('frame.enabled', v == 'frame'), 'bar'),
            Switch('同步系统与应用窗口', '同时切换 GNOME / GTK3 / GTK4 与 Qt 应用深浅色', *C('theme.sync_system', True), True),
            Switch('深色时保持纯黑底 (OLED)', '开启后深色底面始终纯黑（含壁纸取色）；关闭则显示当前色盘的深色底调',
                   TE.pure_black_get, TE.pure_black_set, True),
            Switch('强调色同步到窗口聚焦描边', '换色盘、取色或改强调色时联动聚焦边框颜色', *C('theme.sync_niri_accent', False), False),
            Seg('自动切换深浅色', '按所在城市日出日落或指定时刻自动切换',
                [('off', '关闭'), ('sun', '日出日落'), ('custom', '定时')],
                *C('theme.schedule', 'off'), 'off'),
            Text('浅色开始时间', '24 小时制，如 07:00', *C('theme.light_at', '07:00'), '07:00').when(sched_custom),
            Text('深色开始时间', '24 小时制，如 19:00', *C('theme.dark_at', '19:00'), '19:00').when(sched_custom),
        ),
        Section('材质风格', '设置全局默认材质；下方可按区域单独开关通透液态、纯色或 Material，约 1 秒内生效'),
        Group(
            StyleCards([('black', '纯色岛', '纯黑/纯白底，干净利落，任何壁纸上都清楚'),
                        ('liquid', '通透液态', '背景实时透出，边缘厚玻璃折射；按钮实心'),
                        ('material', 'Material', '色彩从强调色派生，实心柔和层次')],
                       lambda: B.json_get(TE.STYLE_FILE, 'style', 'black'), set_style, 'black'),
            card=False,
        ),
        Group(
            Step('液态折射强度', '所有开启「通透液态」的区域共用该折射强度', 0, 250, lambda: B.json_get(TE.STYLE_FILE, 'bend', 100),
                 lambda v: B.json_set(TE.STYLE_FILE, 'bend', v), 100, step=10, suffix='%'),
        ).when(TE.any_liquid_style),
        FoldGroup(
            '按区域单独设置材质',
            *[Seg(label, desc, TE.STYLE_CHOICES, lambda k=key: TE.part_style_get(k), lambda v, k=key: TE.part_style_set(k, v), 'auto')
              for key, label, desc in TE.STYLE_PART_META],
            Button('全部恢复跟随全局', '清空各区域单独覆写，统一回到上面的全局材质', '全部恢复', reset_part_styles),
            sub='顶栏、展开浮岛、程序坞、音量弹窗、启动器、切换器、通知、菜单可分别开「通透液态」',
            badges=TE.part_style_badges,
            open=False,
        ),
        Section('预设色盘与壁纸取色', '点击卡片立即切换整套明暗色盘（兼容 Noctalia palette.json）'),
        Group(pal_cards, card=False),
        Group(
            Button('从当前壁纸生成色盘', wall_source_sub(), '立即取色', extract_wall),
            Switch('切换静态壁纸时自动取色', '包含幻灯片自动换图时自动更新色盘', *C('theme.auto_wallpaper', False), False),
        ),
        Section('强调色与高级配色'),
        Group(accent_sw),
        hex_fold,
        Section('桌面设置窗口', '也可直接点本窗口右上角「独立窗口 / 切回悬浮」一键切换'),
        Group(Switch('作为普通窗口打开', '可拖动、缩放与平铺，调桌面外观时不挡屏幕', lambda: B.ncfg_get('settings.window', False), set_window, False)),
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
                Button('设置此屏幕的独立壁纸', '前往「外观与风格 → 壁纸」按屏幕选择壁纸', '选壁纸', lambda: app.go('wallpaper')),
            ),
        ]

    return Page(
        '多屏顶栏',
        *mon_items,
        Group(Info('如需调整分辨率、刷新率、缩放和屏幕相对位置，请前往「显示与声音 → 显示与夜间模式」。', 46), card=False),
    )


# ================================================================== 3. Unified Window Rules (Collapsible Cards)
def _rule_badges(r):
    tags = []
    if not isinstance(r, dict):
        return tags
    fl = r.get('floating')
    if fl == 'yes':
        tags.append('总是浮动')
    elif fl == 'no':
        tags.append('总是平铺')
    if r.get('maximized'):
        tags.append('最大化')
    w = str(r.get('width', ''))
    if w in ('33', '50', '67', '80', '100'):
        tags.append({'33': '1/3 宽', '50': '半屏宽', '67': '2/3 宽', '80': '80% 宽', '100': '满宽'}[w])
    bl = r.get('blur')
    if bl == 'on':
        tags.append('强制模糊')
    elif bl == 'off':
        tags.append('禁模糊')
    rad = r.get('radius')
    if isinstance(rad, int):
        tags.append('圆角 %dpx' % rad)
    op = r.get('opacity')
    if isinstance(op, (int, float)):
        tags.append('不透明 %d%%' % int(op))
    ws = r.get('workspace')
    if ws:
        tags.append('工作区 %s' % ws)
    if r.get('block_capture'):
        tags.append('隐私隐藏')
    return tags


def page_rules(app):
    st = {'app_id': '', 'expanded': set(), 'cards': {}}
    page_ref = [None]

    def open_choices():
        existing = set(B.niri_rules())
        cands = [(a, '%s (%s)' % (n, a) if n != a else a) for a, n in B.windows_open() if a not in existing]
        return cands or [('', '（当前没有未配置的新窗口）')]

    def add_rule(app_id):
        app_id = (app_id or '').strip()
        if not app_id:
            return None
        if app_id in B.niri_rules():
            st['expanded'].add(app_id)
            GLib.idle_add(rebuild)
            GLib.idle_add(app.toast, '%s 已有规则，已为你展开' % B.app_name(app_id))
            return None
        ok = B.niri_rule_set(app_id, 'floating', 'yes')
        st['app_id'] = ''
        if ok:
            st['expanded'].add(app_id)
        GLib.idle_add(rebuild)
        GLib.idle_add(app.toast, ('已为 %s 添加规则，请在下卡调节' % B.app_name(app_id)) if ok else '校验失败，已回滚')
        return None

    def pick_from_screen():
        app.toast('请点击桌面上任意窗口以识别其 app-id…')

        def work():
            aid, _title = B.pick_window()
            if aid:
                add_rule(aid)
            else:
                GLib.idle_add(app.toast, '已取消点选窗口')
        threading.Thread(target=work, daemon=True).start()

    def del_rule(app_id):
        def go():
            ok = B.niri_rule_delete(app_id)
            st['expanded'].discard(app_id)
            rebuild()
            app.toast(('已删除 %s 的规则' % B.app_name(app_id)) if ok else '删除失败')
        return go

    def set_field(app_id, key):
        return lambda v: B.niri_rule_set(app_id, key, v)

    add_sec = Section('添加应用规则', '单应用浮动、列宽、模糊、圆角、透明度与隐私隐藏都在这里统一管理')
    add_rows = []
    if not (B.UMBRIEL or B.HYPRLAND):
        add_rows.append(Button('点选屏幕上的窗口', '点按钮后直接点击任意窗口，自动抓取 app-id 添加或展开规则', '点选窗口', pick_from_screen))
    add_rows += [
        Choice('从正在运行的窗口添加', '选中后创建并展开该应用卡片', open_choices, lambda: None, add_rule, None, '选择窗口'),
        Text('按 app-id 手动添加', '如 kitty、firefox、mpv、org.gnome.Nautilus；回车添加', lambda: st['app_id'], add_rule, '输入 app-id 后回车'),
    ]
    add_group = Group(*add_rows)
    list_sec = Section('已配置的窗口规则', '点击任意应用卡片展开/收起详细设置；每次修改自动校验，不通过自动回滚')

    def make_card(aid):
        name = B.app_name(aid)
        sub = aid if name != aid else ''
        was_open = aid in st['expanded']
        card = FoldGroup(
            name,
            Seg('打开方式', None, [('keep', '默认'), ('yes', '总是浮动'), ('no', '总是平铺')],
                lambda a=aid: B.niri_rules().get(a, {}).get('floating', 'keep'), set_field(aid, 'floating'), 'keep'),
            Switch('打开时最大化', None,
                   lambda a=aid: bool(B.niri_rules().get(a, {}).get('maximized', False)), set_field(aid, 'maximized'), False),
            Seg('默认列宽', None, [('keep', '默认'), ('33', '1/3'), ('50', '1/2'), ('67', '2/3'), ('80', '80%'), ('100', '100%')],
                lambda a=aid: str(B.niri_rules().get(a, {}).get('width', 'keep')), set_field(aid, 'width'), 'keep'),
            Seg('背景模糊', None, [('keep', '默认'), ('on', '强制模糊'), ('off', '禁止模糊')],
                lambda a=aid: B.niri_rules().get(a, {}).get('blur', 'keep'), set_field(aid, 'blur'), 'keep'),
            Choice('单独圆角', None,
                   [('keep', '跟随全局'), (0, '0 px（直角）'), (8, '8 px'), (12, '12 px'), (16, '16 px'), (24, '24 px')],
                   lambda a=aid: B.niri_rules().get(a, {}).get('radius', 'keep'), set_field(aid, 'radius'), 'keep'),
            Step('单独不透明度', '最左为跟随全局；看视频/修图可单独设成 100% 不透明', 25, 100,
                 lambda a=aid: int(B.niri_rules().get(a, {}).get('opacity', 25)),
                 lambda v, a=aid: B.niri_rule_set(a, 'opacity', None if v < 30 else int(v)),
                 25, step=5, fmt=lambda v: '跟随全局' if v < 30 else '%d%%' % v),
            Text('打开到指定工作区', '填写工作区名称，留空跟随当前工作区',
                 lambda a=aid: str(B.niri_rules().get(a, {}).get('workspace', '')), set_field(aid, 'workspace'), '留空不限'),
            Switch('录屏与共享屏幕时隐藏此窗口', '适合密码管理器、聊天软件等隐私窗口',
                   lambda a=aid: bool(B.niri_rules().get(a, {}).get('block_capture', False)), set_field(aid, 'block_capture'), False),
            sub=sub,
            badges=lambda a=aid: _rule_badges(B.niri_rules().get(a, {})) or ['默认规则'],
            actions=[('删除', del_rule(aid), False)],
            open=was_open,
        )
        return card

    def rebuild():
        # Preserve current open/close state of cards the user clicked
        for aid, card in list(st['cards'].items()):
            if card.open:
                st['expanded'].add(aid)
            else:
                st['expanded'].discard(aid)
        rules = B.niri_rules()
        new_cards = {}
        items = [add_sec, add_group, list_sec]
        if not rules:
            items.append(Group(Info('还没有按应用自定义的窗口规则。点上方「点选窗口」或选择正在运行的应用即可添加。', 50)))
        else:
            for aid in rules:
                card = make_card(aid)
                new_cards[aid] = card
                items.append(card)
        st['cards'] = new_cards
        if page_ref[0] is not None:
            page_ref[0].items = items
        app.request_draw()

    pg = Page('窗口规则', add_sec, add_group, list_sec, on_sync=rebuild)
    page_ref[0] = pg
    rebuild()
    return pg


# ================================================================== 4. Lock Screen
LOCK_FORMATS = [
    ('%H:%M', '24 小时（23:05）'),
    ('%H:%M:%S', '24 小时带秒（23:05:42）'),
    ('%I:%M %p', '12 小时（11:05 PM）'),
    ('custom', '自定义 strftime…'),
]


def page_lock(app):
    import fprint

    is_wall = lambda: B.ncfg_get('lockscreen.style', 'hyprlock') != 'zihui' and B.ncfg_get('lockscreen.bg_source', 'wallpaper') != 'solid'
    is_solid = lambda: B.ncfg_get('lockscreen.style', 'hyprlock') != 'zihui' and B.ncfg_get('lockscreen.bg_source', 'wallpaper') == 'solid'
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

    def zihui():
        return B.ncfg_get('lockscreen.style', 'hyprlock') == 'zihui'

    def plain():
        return not zihui()

    # --- Fingerprint & authentication state (loaded lazily so search builds stay instant)
    fp = {
        'loaded': False,
        'loading': False,
        'available': False,
        'name': '',
        'fingers': [],
        'stages': 5,
        'pam_so': True,
        'pam_sudo': fprint.pam_enabled('sudo'),
        'pam_polkit': fprint.pam_enabled('polkit'),
        'pick': 'right-index-finger',
        'verifier': None,
        'enroller': None,
        'live_title': '',
        'live_sub': '',
        'live_kind': '',
        'pam_busy': False,
    }

    fp_device_grp = Group(Info('正在检测指纹传感器…', 44))
    fp_list_grp = Group()
    fp_live_grp = Group()

    def _on_lock_page():
        try:
            return not app.closing and app.flat[app.cur][0] == 'lock'
        except Exception:
            return False

    def _stop_active():
        v, fp['verifier'] = fp['verifier'], None
        if v:
            v.stop()
        e, fp['enroller'] = fp['enroller'], None
        if e:
            e.cancel()
        fp['live_title'] = fp['live_sub'] = fp['live_kind'] = ''

    def _watch_leave():
        if not fp['verifier'] and not fp['enroller']:
            return False
        if not _on_lock_page():
            _stop_active()
            _rebuild_fp()
            return False
        return True

    def _finger_options():
        enrolled = set(fp['fingers'])
        return [(fid, label + ('（已录入）' if fid in enrolled else '')) for fid, label in fprint.FINGERS]

    def _pick_default_finger():
        enrolled = set(fp['fingers'])
        for fid, _ in fprint.FINGERS:
            if fid not in enrolled:
                return fid
        return fprint.FINGERS[0][0]

    def _rebuild_fp():
        # 1. Device status row
        if not fp['loaded']:
            fp_device_grp.rows = [Info('正在检测指纹传感器…', 44)]
        elif not fp['available']:
            fp_device_grp.rows = [Item('未检测到指纹传感器', '需要受 libfprint 支持的指纹硬件，且已安装 fprintd', None,
                                       [('重新检测', lambda: _refresh_fp(True), False)])]
        else:
            n = len(fp['fingers'])
            sub = '%s · 已录入 %d 枚指纹' % (fp['name'], n) if n else '%s · 尚未录入指纹' % fp['name']
            acts = []
            if n and not fp['enroller']:
                if fp['verifier']:
                    acts.append(('停止测试', _stop_test, False))
                else:
                    acts.append(('测试识别', _start_test, False))
            acts.append(('刷新', lambda: _refresh_fp(True), False))
            fp_device_grp.rows = [Item('指纹传感器已就绪', sub, None, acts)]

        # 2. Live verify/enroll banner row
        if fp['live_title']:
            cancel_act = [('取消', _stop_all_and_redraw, False)] if (fp['verifier'] or fp['enroller']) else []
            fp_live_grp.rows = [Item(fp['live_title'], fp['live_sub'], None, cancel_act)]
        else:
            fp_live_grp.rows = []

        # 3. Enrolled fingers & enrollment actions
        if fp['available']:
            rows = []
            for fid in fp['fingers']:
                rows.append(Item(fprint.finger_label(fid), fid, None,
                                 [('删除', lambda f=fid: _delete_finger(f), False)]))
            if not fp['fingers']:
                rows.append(Info('还没有录入指纹。在下方选择手指并点击「开始录入」即可。', 44))
            pick_choice = Choice(
                '选择要录入的手指',
                '已录入的手指重新录入会被新样本覆盖；换不同角度按压可提升识别率',
                _finger_options(),
                lambda: fp['pick'],
                lambda v: (fp.__setitem__('pick', v), None)[1],
                fp['pick'],
            )
            rows.append(pick_choice)
            if fp['enroller']:
                rows.append(Button('正在录入「%s」' % fprint.finger_label(fp['pick']), fp['live_sub'] or '请反复轻放并抬起手指', '取消录入', _stop_all_and_redraw))
            else:
                rows.append(Button('录入新指纹', '需要输入一次登录密码授权，随后按提示连续轻触传感器约 %d 次' % fp['stages'], '开始录入', _start_enroll))
            fp_list_grp.rows = rows
        else:
            fp_list_grp.rows = []

        sudo_sw.value = fp['pam_sudo']
        polkit_sw.value = fp['pam_polkit']
        app.request_draw()

    def _stop_all_and_redraw():
        _stop_active()
        _rebuild_fp()

    def _stop_test():
        _stop_active()
        _rebuild_fp()

    def _start_test():
        if not fp['fingers']:
            app.toast('请先录入至少一枚指纹')
            return
        _stop_active()
        fp['live_kind'] = 'test'
        fp['live_title'] = '指纹识别测试中'
        fp['live_sub'] = '请轻触指纹传感器…'

        def on_match():
            fp['verifier'] = None
            fp['live_title'] = '指纹识别通过'
            fp['live_sub'] = '传感器与当前指纹样本工作正常'
            app.toast('指纹识别通过 ✓')
            _rebuild_fp()

        def on_state(kind, text):
            if kind == 'ready':
                fp['live_sub'] = '请轻触指纹传感器进行验证…'
            elif kind in ('no-match', 'retry'):
                fp['live_sub'] = text
            elif kind in ('locked-out', 'error', 'unavailable'):
                fp['verifier'] = None
                fp['live_title'] = '指纹测试已结束'
                fp['live_sub'] = text or '设备不可用'
            _rebuild_fp()

        v = fprint.Verifier(on_match, on_state, max_tries=3)
        fp['verifier'] = v
        v.start()
        GLib.timeout_add(400, _watch_leave)
        _rebuild_fp()

    def _start_enroll():
        if fp['enroller']:
            return
        _stop_active()
        fid = fp['pick']
        fp['live_kind'] = 'enroll'
        fp['live_title'] = '正在录入：%s' % fprint.finger_label(fid)
        fp['live_sub'] = '请在弹出的认证窗口中授权…'

        def on_progress(stage, total, text):
            fp['live_title'] = '正在录入：%s（%d/%d）' % (fprint.finger_label(fid), stage, total)
            fp['live_sub'] = text
            _rebuild_fp()

        def on_done(okv, text):
            fp['enroller'] = None
            fp['live_title'] = ''
            fp['live_sub'] = ''
            app.toast(text)
            _refresh_fp(True)

        e = fprint.Enroller(fid, on_progress, on_done)
        fp['enroller'] = e
        e.start()
        GLib.timeout_add(400, _watch_leave)
        _rebuild_fp()

    def _delete_finger(fid):
        _stop_active()
        app.toast('正在删除 %s（可能需要认证）…' % fprint.finger_label(fid))

        def work():
            okv, msg = S.fprint_delete(fid)
            GLib.idle_add(app.toast, msg)
            _refresh_fp(True)

        threading.Thread(target=work, daemon=True).start()

    def _toggle_pam(target, label, sw, val):
        if fp['pam_busy']:
            actual = fp['pam_' + target]
            GLib.idle_add(lambda: (setattr(sw, 'value', actual), app.request_draw(), False)[2])
            return None
        if val and not fp['pam_so']:
            GLib.idle_add(app.toast, '未找到 /usr/lib/security/pam_fprintd.so，请先安装 fprintd')
            GLib.idle_add(lambda: (setattr(sw, 'value', False), app.request_draw(), False)[2])
            return None
        if val and fp['loaded'] and not fp['fingers']:
            GLib.idle_add(app.toast, '请先在下方录入至少一枚指纹，再开启 %s' % label)
            GLib.idle_add(lambda: (setattr(sw, 'value', False), app.request_draw(), False)[2])
            return None
        fp['pam_busy'] = True
        GLib.idle_add(app.toast, '请在弹出的认证窗口中确认修改 %s' % label)
        try:
            okv = S.fprint_pam_set(target, val)
            actual = S.fprint_pam_enabled(target)
            fp['pam_' + target] = actual

            def finish():
                fp['pam_busy'] = False
                sw.value = actual
                if okv:
                    app.toast('%s已%s' % (label, '开启' if actual else '关闭'))
                else:
                    app.toast('认证已取消，%s未更改' % label)
                app.request_draw()
                return False

            GLib.idle_add(finish)
        except Exception:
            fp['pam_busy'] = False
            actual = fp['pam_' + target]
            GLib.idle_add(lambda: (setattr(sw, 'value', actual), app.request_draw(), False)[2])
        return None

    def _refresh_fp(force=False):
        if fp['loading'] and not force:
            return
        fp['loading'] = True

        def work():
            st = S.fprint_status()

            def apply():
                fp['loading'] = False
                fp['loaded'] = True
                fp['available'] = st['available']
                fp['name'] = st['name']
                fp['fingers'] = st['fingers']
                fp['stages'] = st['stages']
                fp['pam_so'] = st['pam_so']
                fp['pam_sudo'] = st['pam_sudo']
                fp['pam_polkit'] = st['pam_polkit']
                if fp['pick'] in st['fingers'] and len(st['fingers']) < len(fprint.FINGERS):
                    fp['pick'] = _pick_default_finger()
                _rebuild_fp()
                return False

            GLib.idle_add(apply)

        threading.Thread(target=work, daemon=True).start()

    # Load lazily once the user actually views the lock page (never blocks startup search indexing)
    def _poll_open():
        if app.closing:
            return False
        if _on_lock_page() and not fp['loaded'] and not fp['loading']:
            _refresh_fp()
            return False
        return True

    GLib.timeout_add(350, _poll_open)

    sudo_sw = Switch(
        '终端 sudo 指纹认证',
        '修改 /etc/pam.d/sudo：执行 sudo 时优先刷指纹，失败或 15 秒超时自动回退密码',
        lambda: fp['pam_sudo'],
        lambda v: _toggle_pam('sudo', 'sudo 指纹认证', sudo_sw, v),
        False,
    )
    polkit_sw = Switch(
        '管理员密码弹窗（Polkit）指纹',
        '修改 /etc/pam.d/polkit-1：系统提权弹窗支持直接轻触指纹，或随时敲密码回车',
        lambda: fp['pam_polkit'],
        lambda v: _toggle_pam('polkit', '管理员弹窗指纹', polkit_sw, v),
        False,
    )

    return Page(
        '锁屏与认证',
        Section('锁屏样式', '字绘：屏幕碎成字，聚成壁纸和时间，验证通过再拼回来（和 Win+P 是同一个）。锁着时不显示消息内容、日程和窗口标题'),
        Group(
            Seg('锁屏样式', None, [('zihui', '字绘'), ('hyprlock', '简洁')], *C('lockscreen.style', 'hyprlock'), 'hyprlock'),
        ),
        Section('指纹与系统认证', '通过 fprintd 接入指纹解锁与提权认证；修改 sudo / Polkit 规则时不会改动全局 system-auth'),
        fp_device_grp,
        fp_live_grp.when(lambda: bool(fp['live_title'])),
        Group(
            Switch('锁屏指纹解锁', '字绘与简洁锁屏均支持，与键盘密码并行生效，无需等待超时', *C('lockscreen.fingerprint', True), True),
            sudo_sw,
            polkit_sw,
        ),
        Section('已录入的指纹', '可录入多根手指以便不同握持姿势解锁；录入与删除需要验证当前账户权限').when(lambda: fp['available']),
        fp_list_grp.when(lambda: fp['available']),
        Section('背景与模糊（简洁样式）', '修改模糊度或亮度后，后台会话服务会在 1 秒内重新生成锁屏底图').when(plain),
        Group(
            Seg('锁屏背景来源', None, [('wallpaper', '当前壁纸（模糊）'), ('solid', '纯色背景')], *C('lockscreen.bg_source', 'wallpaper'), 'wallpaper').when(plain),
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
        Section('时钟与信息（简洁样式）', '时间字号、格式、欢迎语和提示词，只对简洁样式起作用').when(plain),
        Group(
            Choice('时钟格式', None, LOCK_FORMATS, fmt_get, fmt_set, '%H:%M'),
            Text('自定义时间格式', '标准 strftime 语法，如 %H:%M · %a', *C('lockscreen.clock_format', '%H:%M'), '%H:%M').when(lambda: fmt_get() == 'custom'),
            Step('时钟字号', None, 48, 160, *C('lockscreen.clock_size', 96), 96, step=4, suffix=' px'),
            Switch('显示日期与星期', None, *C('lockscreen.show_date', True), True),
            Switch('显示键盘布局提示', None, *C('lockscreen.show_layout', True), True),
            Text('欢迎语 / 签名', '显示在密码框上方，留空不显示', *C('lockscreen.greeting', ''), '例如：欢迎回来'),
            Text('密码框占位提示', None, *C('lockscreen.placeholder', '输入密码'), '输入密码'),
        ).when(plain),
        Section('预览与自动锁屏'),
        Group(
            Button('立即测试锁屏', '直接进入锁屏界面，支持指纹或登录密码解锁', '锁屏预览', test_lock),
            Item('自动锁屏与睡眠前锁屏策略', '在「电源与电池」中统一管理', None,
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
    ('minimize-window', '最小化当前窗口 (niri)', True),
    ('unminimize-window', '还原最近最小化窗口 (niri)', True),
    ('toggle-window-floating', '切换窗口浮动 (niri)', True),
    ('maximize-column', '最大化当前列 (niri)', True),
    ('fullscreen-window', '全屏当前窗口 (niri)', True),
    ('custom', '自定义 Shell 命令…', False),
]

BIND_CATS = [
    ('all', '全部'),
    ('custom', '已自定义'),
    ('desktop', '桌面与应用'),
    ('window', '窗口与列'),
    ('workspace', '工作区'),
    ('media', '媒体硬件'),
]


def _classify_bind(item):
    t = (item['combo'] + ' ' + item['action'] + ' ' + item['title']).lower()
    if any(k in t for k in ('xf86', 'volume', 'brightness', 'playerctl', 'wpctl', 'audio', 'mic')):
        return 'media'
    if any(k in t for k in ('archipel', 'screenshot', 'lock', 'launch', 'qingyin', 'kitty', 'nautilus', 'chrome', 'spawn')):
        return 'desktop'
    if any(k in t for k in ('workspace', 'overview', 'monitor')):
        return 'workspace'
    if any(k in t for k in ('column', 'window', 'focus', 'move', 'consume', 'expel', 'floating', 'fullscreen', 'maximize', 'close', 'width', 'height')):
        return 'window'
    return 'desktop'


def page_shortcuts(app):
    st = {'combo': '', 'tpl': 'archipel launch', 'cmd': '', 'title': '', 'cat': 'all', 'q': ''}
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
        add_fold.open = True
        if page_ref[0] is not None:
            page_ref[0].target = 0.0
        app.toast('已载入 %s，修改后点「保存快捷键」' % b['combo'])
        app.request_draw()

    def inline_rebind(b, new_combo):
        new_combo = (new_combo or '').strip()
        if not new_combo or new_combo == b['combo']:
            return
        # Check conflict against current bindings
        all_b = B.niri_binds_all()
        conflict = next((x for x in all_b if x['combo'].lower() == new_combo.lower() and x['combo'] != b['combo']), None)
        is_act = b.get('kind') == 'action'
        act_str = b.get('action') or ''
        title_str = b.get('title') or act_str[:28]
        ok = B.niri_bind_rebind(
            b['combo'] if b.get('custom') else '',
            new_combo,
            cmd='' if is_act else act_str,
            action=act_str if is_act else '',
            title=title_str,
        )
        if ok:
            rebuild()
            if conflict:
                cname = conflict['title'] or conflict['action']
                app.toast('已改绑为 %s（注意：覆盖了原「%s」）' % (new_combo, cname[:16]))
            else:
                app.toast('已改绑为 %s' % new_combo)
        else:
            app.toast('键名 %s 校验未通过，未修改' % new_combo)

    def reset_bind(combo):
        def go():
            ok = B.niri_bind_delete(combo)
            rebuild()
            app.toast(('已还原 %s 的自定义绑定' % combo) if ok else '还原失败')
        return go

    def rebuild():
        all_b = B.niri_binds_all()
        # Sort custom overrides first, then preserve order
        all_b.sort(key=lambda x: (not x['custom'],))
        if st['cat'] == 'custom':
            shown = [b for b in all_b if b['custom']]
        elif st['cat'] == 'all':
            shown = all_b
        else:
            shown = [b for b in all_b if _classify_bind(b) == st['cat']]
        q = st['q'].strip().lower()
        if q:
            terms = q.split()
            shown = [b for b in shown if all(t in (b['combo'] + ' ' + b['title'] + ' ' + b['action']).lower() for t in terms)]
        rows = [
            BindRow(
                b['combo'], b['title'], b['action'], b['custom'],
                on_record=(lambda c, b=b: inline_rebind(b, c)),
                on_edit=(lambda b=b: load_into_editor(b)),
                on_reset=(reset_bind(b['combo']) if b['custom'] else None),
            )
            for b in shown[:100]
        ]
        if not rows:
            msg = '还没有自定义快捷键：点任意快捷键右侧的按键药丸即可直接录制改绑。' if st['cat'] == 'custom' else '没有匹配的快捷键，换个关键词试试。'
            rows = [Info(msg, 46)]
        list_g.rows = rows
        app.request_draw()

    def add_bind():
        combo = st['combo'].strip()
        if not combo:
            return app.toast('请先录制或输入按键组合（如 Mod+Shift+T）')
        conflict = next((x for x in B.niri_binds_all() if x['combo'].lower() == combo.lower()), None)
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
            add_fold.open = False
            rebuild()
            if conflict:
                cname = conflict['title'] or conflict['action']
                app.toast('快捷键 %s 已生效（已覆盖原「%s」）' % (combo, cname[:16]))
            else:
                app.toast('快捷键 %s 已生效' % combo)
        else:
            app.toast('校验未通过：请检查按键名格式（如 Mod+Shift+F）')

    def set_cat(v):
        st['cat'] = v
        GLib.idle_add(rebuild)
        return None

    def set_filter(v):
        st['q'] = v
        rebuild()

    combo_row = KeyBind('按键组合', '点「录制按键」直接按键盘，或点输入框手写 XKB 键名', lambda: st['combo'], lambda v: st.__setitem__('combo', v))
    tpl_row = Choice('触发动作', None, [(k, l) for k, l, _a in BIND_TEMPLATES], lambda: st['tpl'], lambda v: (st.__setitem__('tpl', v), None)[1], 'archipel launch')
    cmd_row = Text('自定义命令', '由 sh -c 执行，支持管道与参数', lambda: st['cmd'], lambda v: st.__setitem__('cmd', v), '例如 kitty -e btop', instant=True).when(lambda: st['tpl'] == 'custom')
    title_row = Text('说明文字（可选）', '显示在快捷键浮层中的名称', lambda: st['title'], lambda v: st.__setitem__('title', v), '自动', instant=True)

    add_fold = FoldGroup(
        '新增 / 编辑自定义快捷键',
        combo_row,
        tpl_row,
        cmd_row,
        title_row,
        Button('保存快捷键', '同键位自动覆盖原配置，不破坏主配置文件', '保存快捷键', add_bind),
        sub='点击展开添加新命令绑定；改现有按键可直接点下方列表右侧按键药丸',
        badges=lambda: ['%d 条自定义' % len(B.niri_custom_binds())] if B.niri_custom_binds() else [],
        open=False,
    )

    filter_row = FilterRow('搜索快捷键：输入按键、名称或命令（如 tab、截图、volume）…', lambda: st['q'], set_filter)

    rebuild()
    pg = Page(
        '快捷键',
        Group(filter_row, card=False),
        add_fold,
        Section('快捷键列表', '点右侧按键药丸可直接按键盘改绑；点「编辑」可修改动作命令'),
        Group(Seg('分类', None, BIND_CATS, lambda: st['cat'], set_cat, 'all')),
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
