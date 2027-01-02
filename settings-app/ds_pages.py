"""Pages for the settings island (declarative: rows read current values and apply changes through backend)."""
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import backend as B
import ds_custom_pages as CP
import ds_sys_pages as SP
import sysb as S
import theme_engine as TE
from gi.repository import GLib
from ds_map import BarMap, WinMap
from ds_ui import (
    AppRow, BarCards, Button, Cards, Choice, ColorPick, FilterRow, FoldGroup,
    Group, Health, Info, Item, Page, Section, Seg, Step, StyleCards, Swatches,
    Switch, Text, WallpaperHero,
)

NOTION = Path.home() / '.local/state/notion-now/preferences.json'
WALL_DIR = Path.home() / 'Pictures/wall'
IMG_EXT = {'.jpg', '.jpeg', '.png', '.webp'}


def P(plugin):
    return (lambda k, d=None: B.plugin_get(plugin, k, d)), (lambda k, v: B.plugin_set(plugin, k, v))


def C(path, default=None):
    """(get, set) of one value in settings.json."""
    return (lambda: B.ncfg_get(path, default)), (lambda v: B.ncfg_set(path, v))


def percent(path, default):
    return (lambda: round(float(B.ncfg_get(path, default)) * 100)), (lambda v: B.ncfg_set(path, round(v / 100, 2)))


def face(*names):
    """For Row.when(): is the bar in one of these looks?"""
    return lambda: B.ncfg_get('bar.default.face', 'capsules') in names


def styled(*names):
    return lambda: B.json_get(STYLE_FILE, 'style', 'black') in names


def page_notifications(app):
    get, set_ = P('local/notifd-bell')
    muted_grp = Group()
    recent_grp = Group()

    def _muted_list():
        arr = B.ncfg_get('notifications.muted_apps', [])
        return [str(x).strip() for x in arr if isinstance(x, str) and x.strip()] if isinstance(arr, list) else []

    def _save_muted(items):
        ok = B.ncfg_set('notifications.muted_apps', items)
        GLib.idle_add(_rebuild_mute)
        return ok

    def muted_get():
        return ', '.join(_muted_list())

    def muted_set(v):
        items = [x.strip() for x in re.split(r'[,，\n]+', v or '') if x.strip()]
        return _save_muted(items)

    def _recent_apps():
        try:
            raw = json.loads((Path.home() / '.local/state/notifd/history.json').read_text())
        except (OSError, ValueError):
            raw = []
        seen = []
        for it in reversed(raw if isinstance(raw, list) else []):
            name = str((it or {}).get('app') or (it or {}).get('desktop') or '').strip()
            if name and name not in seen:
                seen.append(name)
            if len(seen) >= 8:
                break
        return seen

    def _unmute(name):
        items = [x for x in _muted_list() if x.lower() != name.lower()]
        _save_muted(items)
        app.toast('已恢复「%s」的通知提醒' % name)

    def _mute(name):
        items = _muted_list()
        if not any(x.lower() == name.lower() for x in items):
            items.append(name)
            _save_muted(items)
            app.toast('已静音「%s」的通知气泡' % name)

    def _rebuild_mute():
        cur = _muted_list()
        cur_low = {x.lower() for x in cur}
        if cur:
            muted_grp.rows = [Item(x, '已静音：不弹气泡、不响声，仅记入通知历史', None,
                                   [('恢复提醒', lambda n=x: _unmute(n), False)]) for x in cur]
        else:
            muted_grp.rows = [Info('当前没有被静音的应用。也可以直接在通知卡片右上角点铃铛图标一键静音。', 44)]
        rec = [x for x in _recent_apps() if x.lower() not in cur_low]
        recent_grp.rows = [Item(x, '最近发过通知的应用', None, [('静音', lambda n=x: _mute(n), False)]) for x in rec[:6]]
        muted_text.sync()
        app.request_draw()

    def send_test():
        B.run(['notify-send', '-a', '桌面设置', '-A', 'ok=知道了', '-A', 'open=测试动作',
               '测试通知', '位置、宽度、动作按钮与停留时长设置已生效'])
        app.toast('已发送测试通知')

    muted_text = Text('手动添加 / 编辑静音列表', '应用名或 desktop id，用逗号隔开，如 firefox, slack', muted_get, muted_set, '留空不屏蔽')
    _rebuild_mute()

    is_toast = lambda: get('style', 'card') in ('card', 'frost')
    return Page('通知',
        Section('样式', '新通知和历史通知的外观与出场方式；悬停卡片右上角可一键静音该应用'),
        Group(Seg('通知样式', '切换立即生效', [('card', '深色卡片'), ('frost', '亮色磨砂'), ('island', '灵动岛'), ('capsule', '栏内胶囊'), ('bell', '铃铛摇出')],
                  lambda: get('style', 'card'), lambda v: set_('style', v), 'card'),
              Seg('通知材质', '可单独为通知开启通透液态或保持纯色', TE.STYLE_CHOICES,
                  lambda: TE.part_style_get('notif'), lambda v: TE.part_style_set('notif', v), 'auto'),
              Button('发送测试通知', '预览当前通知样式、动作按钮、位置与音效', '测试', send_test)),
        Section('弹窗位置与尺寸', '仅「深色卡片」和「亮色磨砂」模式支持调整位置与卡片宽度').when(is_toast),
        Group(Choice('弹出位置', None, [('top-right', '右上角'), ('top-left', '左上角'), ('top-center', '顶部居中'), ('bottom-right', '右下角'), ('bottom-left', '左下角')],
                     *C('notifications.position', 'top-right'), 'top-right'),
              Step('卡片宽度', None, 260, 480, *C('notifications.width', 360), 360, step=10, suffix=' px'),
              Step('最多同时显示', None, 1, 10, *C('notifications.max_visible', 5), 5, suffix=' 条')).when(is_toast),
        Section('隐私与智能免打扰', '全屏看视频/游戏或锁屏时减少打扰'),
        Group(Switch('全屏应用时自动静默弹窗', '全屏时不弹气泡也不响声，静默收入通知中心（紧急通知除外）',
                     *C('notifications.quiet_fullscreen', False), False),
              Switch('锁屏时隐藏新消息计数', '字绘锁屏不再显示“锁屏后来了几条消息”',
                     *C('notifications.lockscreen_hide_count', False), False)),
        Section('停留时长与历史', '按通知紧急程度分别控制自动消失时间'),
        Group(Step('低优先级停留', None, 2, 20, lambda: round(float(B.ncfg_get('notifications.timeout_low', 4.5))),
                   lambda v: B.ncfg_set('notifications.timeout_low', float(v)), 5, suffix=' 秒'),
              Step('普通通知停留', None, 2, 30, lambda: round(float(B.ncfg_get('notifications.timeout_normal', 7.0))),
                   lambda v: B.ncfg_set('notifications.timeout_normal', float(v)), 7, suffix=' 秒'),
              Step('紧急通知停留', '0 秒为一直停留直到手动关闭', 0, 60, lambda: round(float(B.ncfg_get('notifications.timeout_critical', 0))),
                   lambda v: B.ncfg_set('notifications.timeout_critical', float(v)), 0, step=5, fmt=lambda v: '常驻' if v == 0 else '%d 秒' % v),
              Step('历史记录保留上限', None, 20, 500, *C('notifications.history_limit', 150), 150, step=10, suffix=' 条')),
        Section('按应用静音', '匹配到的应用不弹出气泡也不响（仍记入历史；紧急通知除外）'),
        muted_grp,
        Section('最近发过通知的应用', '点一下即可一键静音').when(lambda: bool(recent_grp.rows)),
        recent_grp.when(lambda: bool(recent_grp.rows)),
        Group(muted_text),
        Section('声音', '低优先级通知不响；免打扰时只有紧急通知会响'),
        Group(Switch('通知提示音', None, lambda: get('sound', True), lambda v: set_('sound', v), True),
              *SP.sound_rows(('notify', 'urgent')),
              Seg('系统音效', '普通通知选“系统音效”时用哪一个', [('message', '轻快'), ('message2', '柔和'), ('bell', '铃声'), ('complete', '完成'), ('attention', '提醒')],
                  lambda: get('sound_effect', 'message'), lambda v: set_('sound_effect', v), 'message')),
        on_sync=_rebuild_mute)


def page_clock(app):
    get, set_ = P('local/clock-island')
    return Page('时钟',
        Group(Switch('显示秒', '点开的日历里始终显示秒', lambda: get('show_seconds', False), lambda v: set_('show_seconds', v))).when(face('capsules')),
        Section('番茄钟', '点开时钟就能用'),
        Group(Step('专注时长', None, 1, 180, lambda: get('pomo_focus', 25), lambda v: set_('pomo_focus', v), 25, suffix=' 分钟'),
              Step('短休息', None, 1, 60, lambda: get('pomo_short', 5), lambda v: set_('pomo_short', v), 5, suffix=' 分钟'),
              Step('长休息', None, 1, 90, lambda: get('pomo_long', 15), lambda v: set_('pomo_long', v), 15, suffix=' 分钟'),
              Switch('阶段结束后自动开始下一阶段', None, lambda: get('pomo_auto', True), lambda v: set_('pomo_auto', v), True)))


def page_notion(app):
    def get(k, d=None):
        return B.json_get(NOTION, k, d)

    def set_(k, v):
        return B.json_set(NOTION, k, v)
    token = Path.home() / '.config/notion-now/plan_token'
    cache = Path.home() / '.local/state/notion-now/events.json'

    def status():
        d = B.json_get(cache, 'sources', {}) or {}
        src = d.get('plan') or {}
        if not token.exists():
            return '尚未连接：在下面填入令牌'
        if not src:
            return '还没有同步过'
        age = int(time.time() - float(src.get('updated') or 0))
        ago = '刚刚' if age < 90 else '%d 分钟前' % (age // 60)
        return ('已连接，%s同步' % ago) if src.get('ok') else ('同步失败：%s' % src.get('message', ''))

    def save_token(v):
        v = (v or '').strip()
        if not v:
            return None
        token.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(token, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(v)
        B.run(['systemctl', '--user', 'start', 'archipel-agenda-sync.service'])
        return '令牌已保存，正在同步'

    return Page('日程',
        Section('规划系统', '日程岛读取你的规划系统，并能在岛里新增、修改、完成和删除'),
        Group(Info(status, 40),
              Text('访问令牌', '只保存在本机，权限 600；留空不会改动', lambda: '', save_token, secret=True),
              Button('立即同步', '每两分钟也会自动同步', '同步', lambda: (B.run(['systemctl', '--user', 'start', 'archipel-agenda-sync.service']), '正在同步')[1])),
        Section('栏上胶囊', '日程胶囊如何显示当前活动').when(face('capsules')),
        Group(Seg('活动如何显示', None, [('pinned', '主日程'), ('parallel', '同时显示'), ('rotate', '自动轮播')],
                  lambda: get('display_mode', 'pinned'), lambda v: set_('display_mode', v), 'pinned'),
              Step('同时显示数量', '仅"同时显示"模式', 1, 5, lambda: get('max_visible', 2), lambda v: set_('max_visible', v), 2, suffix=' 项'),
              Step('轮播间隔', '仅"自动轮播"模式', 2, 15, lambda: get('rotate_seconds', 5), lambda v: set_('rotate_seconds', v), 5, suffix=' 秒'),
              Step('标题最多显示', None, 8, 28, lambda: get('title_limit', 18), lambda v: set_('title_limit', v), 18, suffix=' 字'),
              Switch('主题强调色', None, lambda: get('accent_color', False), lambda v: set_('accent_color', v)),
              Switch('活动进度条', None, lambda: get('show_progress', True), lambda v: set_('show_progress', v), True)).when(face('capsules')),
        Section('提醒'),
        Group(Switch('开始前弹出提醒横幅', '日程快开始时，灵动岛自动弹出', lambda: get('island_remind', True), lambda v: set_('island_remind', v), True),
              Step('提前多久', None, 1, 30, lambda: get('island_lead', 5), lambda v: set_('island_lead', v), 5, suffix=' 分钟'),
              Switch('临近结束变色', '剩余时间不足时进度条变橙色', lambda: get('end_warning', True), lambda v: set_('end_warning', v), True),
              Step('结束前多久变色', None, 1, 30, lambda: get('end_warning_minutes', 5), lambda v: set_('end_warning_minutes', v), 5, suffix=' 分钟')))


def page_hub(app):
    get, set_ = P('local/cyber-ruler')
    themes = [('classic', '经典赛博'), ('aviation', '飞行仪表'), ('aviation_spring', '飞行·弹性'), ('glass', '玻璃轨道'), ('pill', '药丸胶囊'),
              ('merged', '合并刻度'), ('stars', '星星'), ('pearls', '珍珠'), ('mercury', '水银'), ('barrel', '桶形'), ('neon', '霓虹'),
              ('islands', '窗口群岛'), ('filmstrip', '桌面底片')]
    return Page('中间刻度尺',
        Section('事件提示', '原版赛博刻度尺的新功能：开启后，这些变化会让刻度尺变形成一个黑色胶囊提示').when(face('capsules')),
        Group(Switch('事件提示', '麦克风、Wi-Fi、蓝牙、勿扰、大小写与数字锁定、电源模式、切歌', lambda: get('events', False), lambda v: set_('events', v), False),
              Switch('输入法切换提示', '切换中英 / 键盘布局时，在胶囊里弹出当前输入法', lambda: get('event_ime', True), lambda v: set_('event_ime', v), True)).when(face('capsules')),
        Group(Switch('单击展开面板', '仅「合并刻度」主题：点当前窗口胶囊，展开所有工作区与窗口的总览，可点击跳转，底部有浮动、全屏、移动、关闭', lambda: get('panel', False), lambda v: set_('panel', v), False)).when(face('capsules')),
        Section('外观', '栏中间的 niri 工作区与窗口刻度尺').when(face('capsules')),
        Group(Switch('黑色灵动岛模式', '仅「合并刻度」主题：打开则当前窗口胶囊平时就是黑色；关闭保持白色胶囊。事件提示都会从胶囊里长出黑岛', lambda: get('island', False), lambda v: set_('island', v), False)).when(face('capsules')),
        Group(Choice('主题', None, themes, lambda: get('theme', 'classic'), lambda v: set_('theme', v), 'classic'),
              Step('宽度', None, 180, 520, lambda: get('width', 300), lambda v: set_('width', v), 300, step=20, suffix=' px'),
              Switch('显示窗口刻度', '关闭则只显示工作区', lambda: get('show_windows', True), lambda v: set_('show_windows', v), True),
              Switch('切换扫光动画', None, lambda: get('animate', True), lambda v: set_('animate', v), True)).when(face('capsules')),
        Group(Switch('事件提示', '麦克风、Wi-Fi、蓝牙、勿扰、大小写锁定这些变化时，在中间说一句', lambda: get('events', False), lambda v: set_('events', v), False)).when(face('words', 'stickers')))


class WallpaperPage(Page):
    """Unified Wallpaper hub: live active hero preview + Static gallery & Dynamic (Wallpaper Engine) switcher."""

    def __init__(self, app):
        self.app = app
        self.part = 'we' if app.part == 'we' else 'static'
        self.files = []
        self.we_items = []
        self.outs = []
        self.thumbs = {}
        self.st = {'target': '', 'cur': B.wall_get(), 'we': B.we_current(), 'q': ''}
        self.static_cards = Cards([], 3, self._pick_static, lambda: self.st['cur'])
        self.we_cards = Cards([], 3, self._pick_we, lambda: self.st['we'], labels=True)
        self.static_gallery_sec = Section('静态图库', '~/Pictures/wall · 加载中…')
        self.we_gallery_sec = Section('Wallpaper Engine 创意工坊', '加载中…')
        self.target_choice = Choice('应用到屏幕', '多显示器时可按屏幕分别指定静态壁纸',
                                    self._target_opts, lambda: self.st['target'], self._set_target, '')
        self.mode_seg = Seg('壁纸类型', None, [('static', '静态壁纸'), ('we', '动态壁纸 (Wallpaper Engine)')],
                            lambda: self.part, self._set_mode, 'static')
        self.hero = WallpaperHero(self._hero_info)
        self.filter_row = FilterRow('按名称筛选图库…', lambda: self.st['q'], self._set_filter)

        slide_opts = [(0, '关闭'), (5, '每 5 分钟'), (10, '每 10 分钟'), (15, '每 15 分钟'), (30, '每 30 分钟'), (60, '每 1 小时'), (120, '每 2 小时')]
        fit_labels = {'cover': '裁剪铺满', 'contain': '完整适应', 'fill': '拉伸填充'}
        self.static_opts = FoldGroup(
            '多屏、缩放与定时轮播',
            self.target_choice,
            Button('上一张', None, '切换', self._nav('previous')),
            Button('下一张', None, '切换', self._nav('next')),
            Button('随机一张', None, '换一张', self._nav('random')),
            Button('清除该屏独立壁纸', '恢复跟随默认壁纸', '跟随默认', self._clear_mon).when(lambda: bool(self.st['target'])),
            Seg('填充方式', None, [('cover', '裁剪铺满'), ('contain', '完整适应'), ('fill', '拉伸填充')], *C('wallpaper.fit', 'cover'), 'cover'),
            Step('切换过渡时长', '0 ms 为瞬切', 0, 2500, *C('wallpaper.transition_ms', 900), 900, step=100, suffix=' ms'),
            Choice('定时自动换壁纸', '从 ~/Pictures/wall 自动轮播', slide_opts, *C('wallpaper.slideshow_min', 0), 0),
            Seg('轮播顺序', None, [('random', '随机'), ('next', '按顺序')], *C('wallpaper.slideshow_order', 'random'), 'random').when(lambda: (B.ncfg_get('wallpaper.slideshow_min', 0) or 0) > 0),
            sub='展开调节多显示器独立壁纸、缩放填充与定时轮播',
            badges=lambda: [
                fit_labels.get(B.ncfg_get('wallpaper.fit', 'cover'), '裁剪铺满'),
                *(['每 %d 分钟轮播' % int(B.ncfg_get('wallpaper.slideshow_min', 0))] if (B.ncfg_get('wallpaper.slideshow_min', 0) or 0) > 0 else []),
                *(['屏幕 %s' % self.st['target']] if self.st['target'] else []),
            ],
            open=False,
        )

        g_scale, s_scale = self._we_pref('scaling')
        g_fps, s_fps = self._we_pref('fps')
        g_sil, s_sil = self._we_pref('silent')
        g_vol, s_vol = self._we_pref('volume')
        scale_labels = {'fill': '填充', 'fit': '适应', 'stretch': '拉伸', 'default': '默认'}
        self.we_opts = FoldGroup(
            '动态壁纸播放设置',
            Seg('缩放方式', None, [('fill', '填充'), ('fit', '适应'), ('stretch', '拉伸'), ('default', '默认')], g_scale, s_scale, 'fill'),
            Seg('帧率上限', '越低越省电', [(15, '15 fps'), (30, '30 fps'), (60, '60 fps')], g_fps, s_fps, 30),
            Switch('静音播放', None, g_sil, s_sil, False),
            Step('播放音量', '关闭静音时生效', 0, 100, g_vol, s_vol, 15, step=5, suffix='%'),
            Button('停止动态壁纸', '停掉 Wallpaper Engine 并恢复静态壁纸', '停止', self._stop_we),
            sub='修改缩放、帧率或声音后会立即重启当前动态壁纸',
            badges=lambda: [
                '%s fps' % (B.we_pref('fps') or 30),
                scale_labels.get(B.we_pref('scaling') or 'fill', '填充'),
                '静音' if B.we_pref('silent') else ('音量 %d%%' % int(B.we_pref('volume') or 15)),
            ],
            open=False,
        )

        self.static_items = [
            self.static_opts,
            self.static_gallery_sec,
            Group(self.filter_row, card=False),
            Group(self.static_cards, card=False),
        ]
        self.we_items_ui = [
            self.we_opts,
            self.we_gallery_sec,
            Group(self.filter_row, card=False),
            Group(self.we_cards, card=False),
        ]
        super().__init__('壁纸', on_sync=self._sync_live)
        self._apply_view()
        threading.Thread(target=self._load_sources, daemon=True).start()

    def _load_sources(self):
        files = sorted([p for p in WALL_DIR.rglob('*') if p.suffix.lower() in IMG_EXT])[:1000] if WALL_DIR.exists() else []
        we_items = B.we_list()
        outs = S.outputs()

        def done():
            self.files = files
            self.we_items = we_items
            self.outs = outs
            self.target_choice.options = self._target_opts()
            self._rebuild_galleries()
            self.app.request_draw()
            return False
        GLib.idle_add(done)

    def _target_opts(self):
        return [('', '全部屏幕（默认）')] + [
            (o['name'], ('内置屏幕 · ' if o['name'].startswith('eDP') else '') + o['name']) for o in self.outs
        ]

    def _cur_static(self):
        t = self.st['target']
        return (B.wall_get(t) or B.wall_get()) if t else B.wall_get()

    def _thumb(self, path):
        if not path:
            return None
        if path not in self.thumbs:
            self.thumbs[path] = None
            self.app.load_thumb(path, self.thumbs)
        return self.thumbs[path]

    def _hero_info(self):
        we_id = self.st['we']
        if we_id:
            it = next((x for x in self.we_items if x['id'] == we_id), None)
            title = it['title'] if it else ('动态壁纸 #%s' % we_id)
            thumb = self._thumb(it['thumb']) if (it and it.get('thumb')) else None
            sub = 'Wallpaper Engine · %s · %s fps' % ((it.get('type') or 'Scene') if it else '运行中', B.we_pref('fps') or 30)
            acts = [('提取壁纸配色', self._extract_now, True), ('停止动态壁纸', self._stop_we, False)]
            return dict(title=title, sub=sub, badge='动态播放中', is_we=True, surf=thumb, actions=acts)
        p = self._cur_static()
        title = Path(p).name if p else '尚未设置壁纸'
        fit_name = {'cover': '裁剪铺满', 'contain': '完整适应', 'fill': '拉伸填充'}.get(B.ncfg_get('wallpaper.fit', 'cover'), '裁剪铺满')
        sub = ('静态壁纸 · %s' % fit_name) + (' · 屏幕 %s' % self.st['target'] if self.st['target'] else '')
        acts = [('提取壁纸配色', self._extract_now, True), ('随机换一张', self._nav('random'), False)]
        return dict(title=title, sub=sub, badge='静态壁纸', is_we=False, surf=self._thumb(p), actions=acts)

    def _sync_live(self):
        self.st['we'] = B.we_current()
        self.st['cur'] = self._cur_static()

    def _set_mode(self, v):
        self.open(v)
        return None

    def open(self, part):
        self.part = 'we' if part == 'we' else 'static'
        self.mode_seg.value = self.part
        self.st['q'] = ''
        self.filter_row.value = ''
        self._rebuild_galleries()
        self._apply_view()
        self.app.request_draw()

    def _apply_view(self):
        head = [Group(self.hero, card=False), Group(self.mode_seg)]
        self.items = head + (self.we_items_ui if self.part == 'we' else self.static_items)

    def chapters(self):
        return [
            ('静态壁纸', self.static_items, lambda: self.open('static')),
            ('动态壁纸', self.we_items_ui, lambda: self.open('we')),
        ]

    def _set_filter(self, v):
        self.st['q'] = v
        self._rebuild_galleries()
        self.app.request_draw()

    def _rebuild_galleries(self):
        q = self.st['q'].strip().lower()
        s_files = [p for p in self.files if not q or q in p.name.lower()]
        self.static_cards.items = [(str(p), p.name, (lambda s=str(p): self._thumb(s))) for p in s_files]
        self.static_gallery_sec.desc = '~/Pictures/wall · %d 张%s' % (len(s_files), ('（筛选自 %d 张）' % len(self.files)) if q else '')
        w_items = [it for it in self.we_items if not q or q in (it['title'] + ' ' + (it.get('type') or '')).lower()]
        self.we_cards.items = [(it['id'], '%s · %s' % (it['title'], it['type'] or '?'), (lambda t=it['thumb']: self._thumb(t))) for it in w_items]
        self.we_gallery_sec.desc = '点一张立即切换 · 共 %d 个创意工坊壁纸' % len(w_items)

    def _set_target(self, v):
        self.st['target'] = v
        self.st['cur'] = self._cur_static()
        self.app.request_draw()
        return None

    def _we_output(self):
        return self.st['target'] or (self.outs[0]['name'] if self.outs else 'eDP-1')

    def _pick_static(self, key):
        tgt = self.st['target']
        we_out = self._we_output()
        had_we = bool(self.st['we'])

        def work():
            B.wall_set(key, tgt or None)
            if had_we:
                B.we_stop(we_out, next_static=key)
                self.st['we'] = ''
            self.st['cur'] = key
            self.app.request_draw()
        threading.Thread(target=work, daemon=True).start()
        self.st['cur'] = key
        if had_we:
            self.app.toast('已停用动态壁纸并平滑切换静态壁纸')
        else:
            self.app.toast(('已为 %s 更换壁纸' % tgt) if tgt else '壁纸已更换')

    def _nav(self, cmd):
        def go():
            tgt = self.st['target']

            def work():
                self.st['cur'] = B.wall_step(cmd, tgt or None) or self.st['cur']
                self.app.request_draw()
            threading.Thread(target=work, daemon=True).start()
        return go

    def _clear_mon(self):
        tgt = self.st['target']
        if not tgt:
            return
        B.wall_clear_monitor(tgt)
        self.st['cur'] = self._cur_static()
        self.app.request_draw()
        self.app.toast('%s 已改回跟随默认壁纸' % tgt)

    def _pick_we(self, wid):
        title = next((it['title'] for it in self.we_items if it['id'] == wid), wid)
        out = self._we_output()
        self.st['we'] = wid
        self.app.toast('正在平滑切换动态壁纸：%s' % title[:18])

        def work():
            ok = B.we_apply(wid, out)
            cur = B.we_current(out)
            if cur:
                self.st['we'] = cur
            if ok:
                GLib.idle_add(self.app.toast, '动态壁纸已生效')
            elif not cur:
                GLib.idle_add(self.app.toast, '应用失败，请看日志')
            self.app.request_draw()
        threading.Thread(target=work, daemon=True).start()

    def _we_pref(self, key):
        def set_(v):
            B.we_pref_set(key, v)
            out = self._we_output()
            cur = B.we_current(out)
            if cur:
                def work():
                    B.we_apply(cur, out)
                    self.app.request_draw()
                threading.Thread(target=work, daemon=True).start()
            return True
        return (lambda: B.we_pref(key)), set_

    def _stop_we(self):
        out = self._we_output()
        nxt = self._cur_static()

        def work():
            B.we_stop(out, next_static=nxt)
            self.st['we'] = ''
            GLib.idle_add(self.app.toast, '已停止动态壁纸，恢复显示静态壁纸')
            self.app.request_draw()
        threading.Thread(target=work, daemon=True).start()

    def _extract_now(self):
        p = self._cur_static()
        if not p and not self.st['we']:
            return self.app.toast('当前没有选中的壁纸')
        self.app.toast('正在提取壁纸主色…')

        def work():
            hx = TE.extract_wallpaper_palette(None if self.st['we'] else p)
            GLib.idle_add(self.app.toast, ('已生成壁纸色盘 %s' % hx.upper()) if hx else '提取失败')
        threading.Thread(target=work, daemon=True).start()


def page_wallpaper(app):
    return WallpaperPage(app)


def N(key):
    return (lambda: B.niri_get(key)), (lambda v: B.niri_set(key, v))


def page_glass(app):
    frosted = lambda: B.niri_get('frost') != 'none' or B.niri_get('term_frost') == 'blur'
    return Page('透明与模糊',
        Group(WinMap(), card=False),
        Section('全局窗口透明度', '100% 是不透明；全屏时永远不透明'),
        Group(Step('正在用的窗口', None, 30, 100, *N('active'), 100, step=1, suffix='%'),
              Step('其他窗口', '没在用的淡一点，一眼看出焦点在哪', 30, 100, *N('inactive'), 100, step=1, suffix='%'),
              Switch('浮动窗口单独设', None, lambda: B.niri_get('float') > 0, lambda on: B.niri_set('float', 95 if on else 0), False),
              Step('浮动窗口', None, 30, 100, lambda: B.niri_get('float') or 95, lambda v: B.niri_set('float', v), 95, step=1, suffix='%').when(lambda: B.niri_get('float') > 0)),
        Section('按应用单独设置', '单应用透明度、浮动、模糊与圆角已统一收口到「窗口规则」，避免规则冲突'),
        Group(Item('管理单应用规则', '当前已配置 %d 个应用规则；可给视频/修图软件单独设成不透明或禁模糊' % len(B.niri_rules()), None,
                   [('去窗口规则', lambda: app.go('rules'), True)], on_click=lambda: app.go('rules'))),
        Section('窗口背景模糊（磨砂）', '窗口半透明时生效；全不透明时无可见变化'),
        Group(Seg('全局背景模糊', '照原来：各应用按各自配置；都磨砂：全部半透明窗口启用毛玻璃', [('keep', '照原来'), ('all', '都磨砂'), ('none', '都清楚')], *N('frost'), 'keep'),
              Seg('终端背景模糊', 'Kitty / Alacritty / Foot / WezTerm / Ghostty 等终端可单独设置', [('follow', '跟随上面'), ('blur', '磨砂'), ('clear', '清楚')], *N('term_frost'), 'follow'),
              Step('模糊强度', '越高越柔和，越耗显卡', 1, 8, *N('passes'), 4).when(frosted),
              Step('模糊半径', None, 1, 20, *N('offset'), 5).when(frosted),
              Step('噪点颗粒', None, 0, 100, *N('noise'), 15, step=5, fmt=lambda v: '%.1f%%' % (v / 10)).when(frosted),
              Step('背景饱和度', None, 50, 250, *N('saturation'), 125, step=5, suffix='%').when(frosted)),
        Group(Info('改动写进 niri/desk-appearance.kdl，niri 检查通过才生效，不通过会自动还原。', 44), card=False))


def shades(key, options):
    now = B.niri_get(key)
    out = [(k, tuple(int(k[i:i + 2], 16) / 255 for i in (1, 3, 5))) for k in options]
    if now not in options and re.fullmatch('#[0-9a-f]{6}([0-9a-f]{2})?', now):
        out.insert(0, (now, tuple(int(now[i:i + 2], 16) / 255 for i in (1, 3, 5))))
    return out


def page_niri(app):
    edged = lambda: B.niri_get('edge') != 'off'
    return Page('边框与间距',
        Group(WinMap(), card=False),
        Section('间距'),
        Group(Step('窗口之间', None, 0, 40, *N('gaps'), 10, suffix=' px'),
              Step('屏幕左右再留', '留出来的地方会露出旁边的窗口', 0, 120, *N('side'), 0, step=4, suffix=' px'),
              Step('屏幕下面再留', None, 0, 80, *N('updown'), 0, step=2, suffix=' px')),
        Section('圆角'),
        Group(Switch('所有窗口用一样的圆角', '关掉时各应用用自己的', *N('radius_on'), False),
              Step('圆角大小', None, 0, 40, *N('radius'), 12, suffix=' px').when(lambda: B.niri_get('radius_on'))),
        Section('描边'),
        Group(Seg('描边', None, [('off', '没有'), ('ring', '只描正在用的'), ('border', '每个都描')], *N('edge'), 'off'),
              Step('粗细', None, 5, 80, *N('edge_width'), 20, step=5, fmt=lambda v: '%.1f px' % (v / 10)).when(edged),
              Swatches('正在用的', None, shades('edge_color', ['#3584e4', '#8b5cf6', '#e66aa3', '#e5484d', '#f08c3a', '#2eb67d', '#ffffff']), *N('edge_color'), '#3584e4').when(edged),
              ColorPick('自定义聚焦描边 HEX', '输入 #RRGGBB 或点吸管从屏幕取色', lambda: B.niri_get('edge_color'), lambda v: B.niri_set('edge_color', v or '#3584e4'),
                        preview=lambda: B.niri_get('edge_color'), pick=TE.pick_screen_color).when(edged),
              Swatches('其他的', None, shades('edge_dim', ['#505050', '#1c1c20', '#9a9aa2', '#fafafa']), *N('edge_dim'), '#505050').when(lambda: B.niri_get('edge') == 'border'),
              ColorPick('自定义非聚焦描边 HEX', None, lambda: B.niri_get('edge_dim'), lambda v: B.niri_set('edge_dim', v or '#505050'),
                        preview=lambda: B.niri_get('edge_dim'), pick=TE.pick_screen_color).when(lambda: B.niri_get('edge') == 'border')),
        Section('阴影'),
        Group(Switch('窗口阴影', None, *N('shadow'), False),
              Step('柔和度', None, 0, 100, *N('softness'), 50, step=5, suffix=' px').when(lambda: B.niri_get('shadow')),
              Step('扩散', None, 0, 30, *N('spread'), 0, suffix=' px').when(lambda: B.niri_get('shadow') and not B.UMBRIEL)),
        Section('标题栏'),
        Group(Switch('让应用去掉自己的标题栏', '应用重新打开后才完全生效，有的应用不听', *N('csd'), False)))


def page_columns(app):
    widths = [('33', '三分之一'), ('50', '一半'), ('67', '三分之二'), ('100', '占满'), ('own', '应用自己定')]
    now = B.niri_get('width')
    if now not in dict(widths):
        widths.append((now, now + '%'))

    def forget():
        if not B.niri_changed():
            return app.toast('这里还没有改过')
        ok = B.niri_forget()
        for key in ('columns', 'niri'):
            app.pages.pop(key, None)
        app.request_draw()
        app.toast('已回到 niri 配置里写的' if ok else '没能还原')
    return Page('排列与鼠标',
        Section('新窗口'),
        Group(Seg('打开时多宽', '个别应用有自己的规则时，以那条规则为准', widths, *N('width'), '50')),
        Section('居中'),
        Group(Seg('把正在用的窗口放到正中', None, [('never', '不'), ('on-overflow', '放不下时'), ('always', '总是')], *N('center'), 'never'),
              Switch('只有一个窗口时居中', None, *N('single'), False)),
        Section('鼠标和窗口'),
        Group(Switch('鼠标移上去就切过去', '不用点', *N('follow'), False),
              *([Switch('切换窗口时鼠标跟过去', None, *N('warp'), False)] if not B.niri_found()['warp'] else []),
              Switch('鼠标碰左上角打开总览', None, *N('corner'), True),
              Switch('再按一次工作区快捷键就回来', '已经在 2 号时再按 2，回到刚才那个', *N('back'), False)),
        Group(Button('还原', '排列、描边、留白、鼠标回到 niri 配置文件里写的样子；透明、圆角和阴影不动', '还原', forget)))


def page_switch(app):
    """Mod+Tab and Alt+Tab (islands/switch), independently configurable."""
    here = Path(__file__).resolve().parents[1]
    native_label = '合成器自带' if B.HYPRLAND else 'niri 自带的'
    styles = [('panel', '从顶栏长出来'), ('strip', '玻璃长条'), ('flip', '立体翻页'), ('niri', native_label)]
    scopes = [('all', '全部工作区'), ('workspace', '当前工作区')]

    def start(argv):
        subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def ensure(v):
        if v != 'niri':                                    # it ends itself when neither is wanted; a second one ends at once
            ans = B._host_query({'cmd': 'ensure', 'name': 'switch'}, 'gl_host')
            if not (ans and ans.get('ok')):
                start(['python3', str(here / 'islands/kit/run.py'), str(here / 'islands/switch/switch_island.py')])

    def mod_style_get():
        return B.ncfg_get('switch.style', 'panel')

    def mod_style_set(v):
        # Preserve Alt+Tab's effective style before changing Win+Tab if Alt+Tab hasn't been customized yet.
        if not B.ncfg_get('switch.alt_style', ''):
            B.ncfg_set('switch.alt_style', mod_style_get())
        ok = B.ncfg_set('switch.style', v)
        ensure(v)
        return ok

    def alt_style_get():
        return B.ncfg_get('switch.alt_style', '') or mod_style_get()

    def alt_style_set(v):
        ok = B.ncfg_set('switch.alt_style', v)
        ensure(v)
        return ok

    mod_ours = lambda: mod_style_get() != 'niri'
    alt_ours = lambda: alt_style_get() != 'niri'
    return Page('切换窗口',
        Section('Win + Tab（默认全部工作区）', '按住 Win 点 Tab，加 Shift 往回选，松开切过去，Esc 取消；Win + ` 切同程序窗口'),
        Group(Seg('样子', None, styles, mod_style_get, mod_style_set, 'panel'),
              Seg('显示哪些窗口', None, scopes, *C('switch.scope', 'all'), 'all').when(mod_ours),
              Button('看看效果', '方向键或鼠标选，回车切过去，Esc 关掉', '打开', lambda: start([str(here / 'bin/archipel-windows'), 'next', 'mod', 'stay'])).when(mod_ours)),
        Section('切换器材质', '可单独为窗口切换器开启通透液态、纯色或 Material'),
        Group(Seg('窗口切换器材质', '与「外观与主题 → 按区域单独设置材质」同步', TE.STYLE_CHOICES,
                  lambda: TE.part_style_get('switch'), lambda v: TE.part_style_set('switch', v), 'auto')),
        Section('Alt + Tab（默认当前工作区）', '按住 Alt 点 Tab，样式与窗口范围独立于 Win + Tab；Alt + ` 切同程序窗口'),
        Group(Seg('样子', None, styles, alt_style_get, alt_style_set, 'panel'),
              Seg('显示哪些窗口', None, scopes, *C('switch.alt_scope', 'workspace'), 'workspace').when(alt_ours),
              Button('看看效果', '方向键或鼠标选，回车切过去，Esc 关掉', '打开', lambda: start([str(here / 'bin/archipel-windows'), 'next', 'alt', 'stay'])).when(alt_ours)))


def page_motion(app):
    min_state = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'archipel/minimize-style'

    def write_min_state(style=None, dur=None):
        st = style if style is not None else B.ncfg_get('minimize.style', 'genie')
        ms = dur if dur is not None else B.ncfg_get('minimize.duration', 420)
        if st not in ('genie', 'scale', 'drop'):
            st = 'genie'
        ms = max(160, min(900, int(ms or 420)))
        try:
            min_state.parent.mkdir(parents=True, exist_ok=True)
            tmp = min_state.with_suffix('.tmp')
            tmp.write_text('%s\t%d\n' % (st, ms))
            os.replace(tmp, min_state)
        except OSError:
            pass

    def min_style_get():
        v = B.ncfg_get('minimize.style', 'genie')
        return v if v in ('genie', 'scale', 'drop') else 'genie'

    def min_style_set(v):
        ok = B.ncfg_set('minimize.style', v)
        write_min_state(style=v)
        return ok

    def min_dur_get():
        return max(200, min(700, int(B.ncfg_get('minimize.duration', 420) or 420)))

    def min_dur_set(v):
        ok = B.ncfg_set('minimize.duration', int(v))
        write_min_state(dur=int(v))
        return ok

    def force(title, sub, key):
        usual = B.WOBBLE_USUAL[key]
        return Step(title, sub, 0, 200, lambda: B.wobble_all()[key], lambda v: B.wobble_set(key, v), usual, step=10,
                    fmt=lambda v: '%d%%' % v if v else '关').when(B.wobble_on)
    return Page('动画与手感',
        Section('动画'),
        Group(*[] if (B.UMBRIEL or B.HYPRLAND) else [Seg('动画预设', '立即生效', [(k, B.ANIM_LABELS.get(k, k)) for k in B.niri_presets()] or [('', '（无预设）')],
                  lambda: B.niri_anim_get(), lambda v: B.niri_anim_set(v), '')],
              Step('整体速度', '100% 为预设原速，数值越大越慢', 25, 400, *N('slowdown'), 100, step=25, suffix='%')),
        *[] if (B.UMBRIEL or B.HYPRLAND) else (
            Section('最小化动画', 'Win + X 最小化与程序坞还原动效；无需重启 niri 立即生效'),
            Group(Seg('最小化风格', '神奇吸入：流体通道 · 优雅缩放：弧线缩放 · 液态水滴：玻璃水滴',
                      [('genie', '神奇吸入'), ('scale', '优雅缩放'), ('drop', '液态水滴')],
                      min_style_get, min_style_set, 'genie'),
                  Step('动画时长', '数值越大越从容柔和（默认 420 ms）', 200, 700, min_dur_get, min_dur_set, 420, step=20, suffix=' ms'),
                  Switch('最小化时程序坞探头接住', '自动隐藏模式下，按下 Win + X 时程序坞短暂浮出接住窗口再收回', *C('dock.peek_on_minimize', True), True)),
            Section('物理效果', '需要带物理效果的 niri；马上生效，拉到最左就是关'),
            Group(Switch('物理效果', '关掉就和原来的 niri 一样；再打开时，下面的数值还在', B.wobble_on, B.wobble_switch, True),
                  force('拖动和改大小', '窗口像软布一样跟着手', 'drag'),
                  force('打开和关闭', '新窗口鼓出来，关掉的瘪下去', 'swell'),
                  force('并列和拆开', '窗口并进一列、再分出来时像果冻', 'jelly'),
                  force('上下切工作区', '窗口拉长一下再缩回来', 'stretch'),
                  force('相撞', '互换、撞到头时', 'bump'),
                  force('左右切换', '像一节节车厢，前后依次开动', 'train'))))


FACES = [('capsules', '胶囊', '每样东西一个圆角小底'), ('words', '只有字', '粗体字和细线图标写在一块底上'),
         ('stickers', '贴纸', '没有底，每样东西都是会动的贴纸'), ('fused', '连体玻璃', '三块玻璃，选中的地方是蓝色')]


def fonts():
    rc, out, _ = B.run(['fc-list', ':lang=zh-cn', 'family'])
    known = {'Source Han Sans CN': '思源黑体', 'Noto Sans SC': None, 'Noto Sans CJK SC': None, 'Noto Serif CJK SC': '思源宋体', 'Noto Serif SC': None, 'KaiTi': '楷体', 'FangSong': '仿宋', 'DengXian': '等线',
             'Microsoft YaHei': '微软雅黑', 'SimHei': '黑体', 'SimSun': '宋体', 'NSimSun': None}
    names = sorted({line.split(',')[0].strip() for line in out.splitlines()} - {''})
    return [('', '默认（思源黑体）')] + [(n, known.get(n, n)) for n in names if known.get(n, n) and n != 'Source Han Sans CN' and not re.search(r'\b(HK|JP|KR|TC|Mono)\b', n)]


WHEEL = [('', '左右切窗口'), ('spaces', '上下切工作区'), ('volume', '音量'), ('brightness', '亮度'), ('none', '什么都不做')]


def page_bar(app):
    b = 'bar.default.'

    def ground():
        base = B.ncfg_get(b + 'base', 'glass')
        return base if base == 'glass' or float(B.ncfg_get(b + 'ground', 1.0)) > .01 else 'none'

    def air():
        v = B.ncfg_get(b + 'air', -1)
        return v if isinstance(v, (int, float)) and v >= 0 else 4

    def set_ground(v):
        if v != 'glass':
            B.ncfg_set(b + 'ground', 0.0 if v == 'none' else 1.0)
        return B.ncfg_set(b + 'base', 'glass' if v == 'glass' else 'strip')
    def edge_pad():
        v = B.ncfg_get(b + 'edge_padding', -1)
        if isinstance(v, (int, float)) and v >= 0:
            return int(v)
        f = B.ncfg_get(b + 'face', 'capsules')
        return {'fused': 27, 'words': 22, 'stickers': 16}.get(f, 20)
    fused, drawn, capsules = face('fused'), face('fused', 'words', 'stickers'), face('capsules')
    smoky = lambda: face('words')() and ground() == 'glass'
    return Page('样式与外观',
        Section('顶栏样式', '下面只列出当前选中样式实际生效的调节项'),
        Group(BarCards(FACES, *C(b + 'face', 'capsules'), 'capsules'), card=False),
        Section('顶栏深浅与材质', '可独立于系统与应用窗口设置当前顶栏明暗和通透液态材质').when(face('fused', 'capsules', 'words')),
        Group(Seg('顶栏深浅', '跟随主题：随「外观与主题 → 主题与风格」自动切换；选深色或浅色则仅固定顶栏本身', [('auto', '跟随主题'), ('dark', '深色'), ('light', '浅色')], *C(b + 'tone', 'auto'), 'auto').when(face('fused', 'capsules')),
              Seg('顶栏材质', '可单独为顶栏开启通透液态、纯色或 Material（与主题页同步）', TE.STYLE_CHOICES,
                  lambda: TE.part_style_get('bar'), lambda v: TE.part_style_set('bar', v), 'auto')).when(face('fused', 'capsules', 'words')),
        Section('尺寸与留白').when(drawn),
        Group(Step('整体缩放', '字、图标和玻璃一起缩放', 65, 130, *C(b + 'size', 100), 100, step=5, suffix='%'),
              Step('上下留白', '栏与屏幕顶边、与窗口之间的距离', 0, 12, air, lambda v: B.ncfg_set(b + 'air', v), 4, suffix=' px'),
              Step('左右边距', '栏最左/最右与屏幕边缘的间距', 0, 64, edge_pad, lambda v: B.ncfg_set(b + 'edge_padding', int(v)), 27, step=2, suffix=' px')).when(drawn),
        Section('连体玻璃细节').when(fused),
        Group(Step('圆角大小', '0 为直角', 0, 17, *C(b + 'round', 17), 17, suffix=' px'),
              Step('两端内边距', '内容离玻璃边缘的距离', 40, 200, *C(b + 'room', 100), 100, step=10, suffix='%'),
              Step('组件间距', None, 6, 48, *C(b + 'apart', 20), 20, step=2, suffix=' px')).when(fused),
        Section('字体').when(fused),
        Group(Choice('字体', None, fonts, *C(b + 'font', ''), ''),
              Seg('字重', None, [(True, '粗体'), (False, '常规')], *C(b + 'heavy', True), True)).when(fused),
        Section('胶囊细节').when(capsules),
        Group(Step('顶栏高度', '默认 34 px', 24, 56, *C(b + 'thickness', 34), 34, step=2, suffix=' px'),
              Switch('胶囊底背景', '每个组件带一个圆角底', *C(b + 'capsule', True), True),
              Step('胶囊底不透明度', None, 0, 100, *percent(b + 'capsule_opacity', .5), 50, step=5, suffix='%'),
              Step('胶囊圆角', None, 0, 20, *C(b + 'radius', 15), 15, suffix=' px'),
              Step('组件间距', None, 0, 30, *C(b + 'spacing', 6), 6, suffix=' px'),
              Step('两端留白', None, 0, 60, *C(b + 'padding', 14), 14, step=2, suffix=' px'),
              Step('整条栏背景不透明度', '0% 为完全透明', 0, 100, *percent(b + 'background_opacity', 0.0), 0, step=10, suffix='%')).when(capsules),
        Section('贴纸').when(face('stickers')),
        Group(Switch('小幽灵送歌', '换歌时它飞过去，把旧歌名撞掉，带来新的', *C(b + 'ghost', True), True),
              Switch('灯光一直亮着', '平时也有彩色的光；关掉就只在有事时亮', *C(b + 'lights', False), False)).when(face('stickers')),
        Section('文字栏底色').when(face('words')),
        Group(Seg('底面材质', '玻璃：浮着的圆角长条，透出后面的壁纸', [('glass', '玻璃'), ('strip', '深色条'), ('none', '透明无底')], ground, set_ground, 'glass'),
              Step('玻璃压暗程度', '壁纸很亮、字看不清时调高', 0, 90, *percent(b + 'smoke', .3), 30, step=5, suffix='%').when(smoky)).when(face('words')),
        Section('层级与预留空间', '对所有顶栏样式生效'),
        Group(Seg('显示层级', '置顶会盖住浮层，底层贴近壁纸', [('top', '正常 (Top)'), ('overlay', '置顶 (Overlay)'), ('bottom', '底层 (Bottom)')], *C(b + 'layer', 'top'), 'top'),
              Switch('为顶栏预留屏幕空间', '关闭后窗口可以延伸到顶栏下方', *C(b + 'reserve_space', True), True)),
        Section('空白处滚轮'),
        Group(Choice('在空白处滚滚轮', '各组件上面的滚轮在「组件与排列」里单独设', WHEEL, *C(b + 'wheel', ''), ''),
              Text('自定义向上滚命令', '留空使用默认向左切列',
                   lambda: B.ncfg_get(b + 'scroll_up', '') if isinstance(B.ncfg_get(b + 'scroll_up', ''), str) else '',
                   lambda v: B.ncfg_set(b + 'scroll_up', v.strip() if v.strip() else ['niri', 'msg', 'action', 'focus-column-left']),
                   '默认：向左切列').when(lambda: not B.ncfg_get(b + 'wheel', '')),
              Text('自定义向下滚命令', '留空使用默认向右切列',
                   lambda: B.ncfg_get(b + 'scroll_down', '') if isinstance(B.ncfg_get(b + 'scroll_down', ''), str) else '',
                   lambda v: B.ncfg_set(b + 'scroll_down', v.strip() if v.strip() else ['niri', 'msg', 'action', 'focus-column-right']),
                   '默认：向右切列').when(lambda: not B.ncfg_get(b + 'wheel', ''))),
        Section('速控中心', '右键点击顶栏中间组件（或运行 archipel control）弹出；可按需精简模块'),
        Group(Switch('壁纸速切卡片', '预览当前静态/动态壁纸，一键切上一张/随机/下一张', *C('control.show_wallpaper', True), True),
              Switch('外观与配色', '快速切换浅色/深色、液态/纯色/Material 材质、预设配色与壁纸取色', *C('control.show_appearance', True), True),
              Switch('系统快捷开关', '勿扰模式、护眼夜览、防息屏与顶栏形态快切', *C('control.show_toggles', True), True),
              Switch('性能模式切换', '省电 / 平衡 / 性能三段切换（需 power-profiles-daemon）', *C('control.show_power_profile', True), True),
              Switch('底部快捷工具行', '截屏、录屏、取色与排列顶栏', *C('control.show_tools', True), True)))


# ------------------------------------------------------------------ the parts of the bar, one at a time
ABOUT = dict(clock='时间；点开是日历、计时器和番茄钟', agenda='现在和接下来的日程；点开是时间轴', media='正在放的歌；点开是播放器', ruler='正在看的窗口和工作区', tray='输入法、后台应用的图标',
             bell='通知；点开是通知中心', status='蓝牙、Wi-Fi、音量、亮度；点开是控制面板', battery='电量', grok='Grok Bot 的小队', power='锁屏、睡眠、重启、关机', awake='打开后不会自动关屏和睡眠',
             pick='取屏幕上的颜色', shot='截图、标注、录屏', settings='打开这里', apps='打开启动器')
ACTIONS = [('', '原来的'), ('none', '什么都不做'), ('archipel control', '速控中心'), ('archipel launch', '启动器'), ('archipel say', '一句话'), ('archipel settings', '桌面设置'), ('archipel-screenshot', '截图'),
           ('archipel pick', '取色'), ('niri msg action toggle-overview', '工作区总览'), ('wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle', '静音 开/关'),
           ('archipel awake toggle', '防休眠 开/关'), ('menu:power', '电源菜单'), ('archipel-lock', '锁屏'), ('own', '自己写命令…')]


class Parts(Page):
    """Sticky interactive bar map pinned at the top, and below it the scrollable settings of the chosen part."""

    def __init__(self, app):
        self.app, self.made, self.part = app, {}, ''
        self.map = BarMap(lambda: self.part, self.open)
        super().__init__('组件与排列', pinned=[self.map])
        self.open(app.part or 'clock')

    def items_of(self, name):
        if name not in self.made:
            self.made[name] = part_items(self.app, name, self)
        return self.made[name]

    def open(self, name):
        if name not in B.part_names():
            name = 'clock'
        self.part = name
        self.target = 0.0
        self.scroll.snap(0.0)
        self.items = list(self.items_of(name))
        self.app.request_draw()

    def renew(self, name=None):
        """Something was added or removed: everything is made again."""
        self.made.clear()
        self.map.read_at = 0.0
        self.open(name or self.part)

    def chapters(self):
        return [(title, self.items_of(n), lambda n=n: self.open(n)) for n, title, _u in B.all_parts()]


def click_row(name, key, title, sub):
    path = 'component."%s".%s' % (name, key)
    known = [k for k, _l in ACTIONS]
    get = lambda: B.ncfg_get(path, '')
    return [Choice(title, sub, ACTIONS, lambda: get() if get() in known else 'own', lambda v: B.ncfg_set(path, v), ''),
            Text('命令', '用您自己的身份运行；回车确认', lambda: '' if get() == 'own' else get(), lambda v: B.ncfg_set(path, v or 'own'), '如 kitty').when(lambda: get() not in known or get() == 'own')]


def part_items(app, name, page):
    o = lambda key, usual=None: C('component."%s".%s' % (name, key), usual)
    title = {n: t for n, t, _u in B.all_parts()}[name]
    fused, own = face('fused'), name in B.customs()
    sides = [('start', '左'), ('center', '中'), ('end', '右'), ('', '不放')]
    there = lambda: bool(B.bar_side(name))

    def put(v):
        ok = B.bar_put(name, v)
        page.map.read_at = 0.0
        return ok

    def step(by):
        def go():
            lay = B.bar_layout()
            names = lay.get(B.bar_side(name))
            if not names:
                return
            i = names.index(name)
            j = max(0, min(len(names) - 1, i + by))
            names.insert(j, names.pop(i))
            B.ncfg_set('layout', lay)
            page.map.read_at = 0.0
            app.request_draw()
        return go
    side = Seg('放在哪', None, sides, lambda: B.bar_side(name), put, '')
    side.test = lambda: setattr(side, 'value', B.bar_side(name)) or True        # it may have been dragged elsewhere meanwhile
    out = [Section(title, ABOUT.get(name, '自己做的' if own else '')),
           Group(side, Item('先后', '也可以在上面直接拖', None, [('往左', step(-1), False), ('往右', step(1), False)]).when(there))]
    show, isle = [], []
    if name == 'clock':
        show = [Switch('显示秒', None, *o('seconds', False), False), Switch('12 小时制', None, *o('twelve', False), False),
                Seg('旁边写日期', None, [('', '不写'), ('day', '日期'), ('week', '星期'), ('both', '都写')], *o('date', ''), ''),
                Switch('旁边写天气', '城市与经纬度在“系统与方案 → 日期、语言与天气”里设', *o('weather', False), False),
                Switch('显示运行中的计时器 / 番茄钟 / 秒表', '运行中自动在时间旁边显示进度环与倒计时', *o('show_timer', True), True),
                Text('自定义时间格式 (strftime)', '留空按上方开关；如 %H:%M · %a', *o('format', ''), '留空使用默认')]
        isle = page_clock(app)
    elif name == 'agenda':
        show = [Step('标题最长', None, 40, 420, *o('length', 150), 150, step=10, suffix=' px'),
                Seg('前面写', None, [('time', '几点开始'), ('left', '还有多久'), ('none', '不写')], *o('when', 'time'), 'time'),
                Seg('没有日程时', None, [('date', '写日期'), ('words', '写“没有安排”'), ('none', '收起来')], *o('idle', 'date'), 'date')]
        isle = page_notion(app)
    elif name == 'media':
        show = [Switch('封面', None, *o('cover', True), True), Switch('歌手', '歌名后面有空位时才写', *o('artist', True), True),
                Step('歌名最长', None, 60, 460, *o('length', 190), 190, step=10, suffix=' px'),
                Seg('暂停时', None, [('show', '留着'), ('hide', '收起来')], *o('paused', 'show'), 'show')]
        isle = page_media(app)
    elif name == 'ruler':
        deck = lambda: B.ncfg_get('bar.default.middle', 'icons') == 'deck'
        show = [Seg('样子', '叠着的玻璃：一片是一个工作区，展开后看得到每个窗口，能点能拖', [('icons', '程序图标'), ('deck', '叠着的玻璃')], *C('bar.default.middle', 'icons'), 'icons'),
                Seg('怎么展开', None, [('touch', '鼠标一碰'), ('click', '点一下')], *C('bar.default.opens', 'touch'), 'touch').when(deck),
                Switch('写出窗口的名字', None, *o('name', True), True).when(lambda: not deck()),
                Step('名字最长', None, 60, 420, *o('length', 240), 240, step=10, suffix=' px'),
                Step('最多几个图标', None, 2, 16, *o('most', 9), 9, suffix=' 个').when(lambda: not deck())]
        isle = page_hub(app)
    elif name == 'tray':
        show = [Switch('输入法（中 / En）', None, *o('ime', True), True), Switch('打开托盘的箭头', '关掉后用不到固定以外的图标', *o('arrow', True), True)]
        isle = page_tray(app)
    elif name == 'bell':
        show = [Seg('有新通知时', None, [('number', '写几条'), ('dot', '一个蓝点'), ('none', '不提示')], *o('count', 'number'), 'number'),
                Switch('没有新通知时收起来', '勿扰时仍然显示', *o('hide', False), False)]
        isle = [Group(Item('通知弹出的样式和声音', '在「浮岛与工具 → 通知」', None, [('去看看', lambda: app.go('noti'), False)], on_click=lambda: app.go('noti')))]
    elif name == 'status':
        show = [Switch(t, None, *o(k, True), True) for k, t in (('bluetooth', '蓝牙'), ('wifi', 'Wi-Fi'), ('volume', '音量'), ('brightness', '亮度'))] + [
            Switch('隐私提示点（麦克风/摄像头/共享屏幕）', '应用调用麦克风、摄像头或共享屏幕时在顶栏显示彩色圆点', *o('privacy', True), True),
            Switch('一直写出音量数字', None, *o('number', False), False), Switch('调节时旁边出现长条', None, *o('bars', True), True)]
        isle = page_status(app)
    elif name == 'battery':
        w = 'widget.battery.'
        show = [Switch('写出百分比', None, *o('number', True), True)]
        isle = [Group(Switch('插着电时收起来', None, *C(w + 'hide_when_plugged', True), True))]
    elif name == 'grok':
        moving = lambda: B.plugin_get('local/grok-bot', 'animate', True) is not False
        show = [Step('头像大小', None, 60, 150, *o('size', 100), 100, step=5, suffix='%'),
                Step('头像间距', '小了就互相遮住一点', 10, 40, *o('gap', 20), 20, suffix=' px'),
                Step('旁边最多站几个', '多出来的写成 +几', 0, 10, *o('most', 6), 6, suffix=' 个'),
                Step('动作幅度', '摇摆、起伏和眼神；0% 只眨眼', 0, 250, *o('reach', 100), 100, step=10, suffix='%').when(moving),
                Step('动作快慢', None, 20, 300, *o('speed', 100), 100, step=10, suffix='%').when(moving),
                Switch('眼睛跟着鼠标', '鼠标移到旁边的图标上时，看向鼠标', *o('follow', False), False)]
        isle = page_grok(app)
    elif own:
        isle = [Section('内容'), Group(*custom_rows(app, name, page))]
    if show:
        out += [Section('栏上显示内容', '适用于「连体玻璃」顶栏样式').when(fused),
                Group(*show).when(fused),
                Group(Item('该组件有更多栏上显示选项', '仅在「连体玻璃」样式下生效；切换样式后即可调节', None,
                           [('切换样式', lambda: app.go('bar'), False)], on_click=lambda: app.go('bar'))).when(lambda: not fused())]
    out += list(isle.some.all) if isinstance(isle, Page) else isle
    if not own:
        clicks = [r for key, t, sub in (('do_left', '左键', None), ('do_right', '右键', None), ('do_middle', '中键', None)) for r in click_row(name, key, t, sub)]
        out += [Section('点它的时候', '默认是“原来的”；左键改掉后，就打不开它自己的面板了'),
                Group(*clicks, Choice('滚轮', None, [('', '原来的'), *[(k or 'windows', t) for k, t in WHEEL]], *o('do_wheel', ''), ''))]

        def reset():
            B.ncfg_set('component."%s"' % name, {})
            page.renew(name)
            app.toast('%s 已恢复默认' % title)
        out.append(Group(Button('恢复这一块的默认', '栏上显示什么、点击和滚轮；位置不变', '恢复', reset)))
    return out


TEMPLATES = [('时间日期', dict(icon='📅', text='', command="date '+%-m月%-d日'", every=30)),
             ('处理器占用', dict(icon='🔥', text='', command="awk '/^cpu /{print $2+$4,$2+$4+$5}' /proc/stat; sleep .5; awk '/^cpu /{print $2+$4,$2+$4+$5}' /proc/stat", every=3)),
             ('内存占用', dict(icon='🧠', text='', every=5, command="free | awk '/^Mem/{p=$3/$2; printf \"{\\\"text\\\":\\\"%d%%\\\",\\\"progress\\\":%.2f}\", p*100, p}'")),
             ('打开程序的按钮', dict(icon='🚀', text='', click='kitty')),
             ('自己的菜单', dict(icon='📚', text='', menu=[{'icon': '🌐', 'text': '浏览器', 'run': 'xdg-open https://www.bing.com'}, {'icon': '📁', 'text': '文件', 'run': 'nautilus --new-window'}]))]
TEMPLATES[1][1]['command'] = "a=$(awk '/^cpu /{print $2+$4\" \"$2+$4+$5}' /proc/stat); sleep .5; b=$(awk '/^cpu /{print $2+$4\" \"$2+$4+$5}' /proc/stat); echo $a $b | awk '{p=($3-$1)/($4-$2); printf \"{\\\"text\\\":\\\"%d%%\\\",\\\"progress\\\":%.2f}\", p*100, p}'"


def custom_rows(app, n, page):
    """The settings of a component made by the user."""
    def field(n, key, title, sub, ph=''):
        def put(v):
            if key == 'every':
                try:
                    v = max(1, int(float(v)))
                except ValueError:
                    return False
            return B.custom_set(n, key, v)
        return Text(title, sub, lambda: str(B.customs().get(n, {}).get(key, '')), put, ph)

    def menu_line(n, k):
        def get():
            items = B.customs().get(n, {}).get('menu') or []
            return '%s %s = %s' % (items[k].get('icon', ''), items[k].get('text', ''), items[k].get('run', '')) if k < len(items) else ''

        def put(v):
            items = list(B.customs().get(n, {}).get('menu') or [])
            left, _, run = v.partition('=')
            words = left.split()
            icon = words.pop(0) if len(words) > 1 else ''
            new_ = {'icon': icon, 'text': ' '.join(words), 'run': run.strip()} if v.strip() else None
            if k < len(items):
                items[k:k + 1] = [new_] if new_ else []
            elif new_:
                items.append(new_)
            return B.custom_set(n, 'menu', items)
        return Text('第 %d 项' % (k + 1), '写法：图标 名字 = 命令；清空就是删掉' if k == 0 else None, get, put, '空')
    def delete():
        ok = B.custom_delete(n)
        app.pages.pop('custom', None)
        page.renew('clock')
        app.toast('已删除' if ok else '没能删除')
    d = B.customs().get(n, {})
    rows = [field(n, 'title', '名字', None), field(n, 'icon', '图标', '一个表情、文字，或系统图标名，如 mail-unread-symbolic', '没有'),
            field(n, 'text', '固定文字', '有命令时显示命令的结果', '没有'), field(n, 'command', '显示这个命令的结果', '第一行文字，或 JSON（见 README）', '没有'),
            field(n, 'every', '隔几秒更新', None, '10'), field(n, 'click', '左键运行', 'menu:%s 表示打开下面的菜单' % n, '没有'),
            field(n, 'right', '右键运行', None, '没有'), field(n, 'up', '滚轮向上', None, '没有'), field(n, 'down', '滚轮向下', None, '没有'),
            field(n, 'color', '颜色', '如 #ff8800', '跟随主题')]
    if d.get('menu') is not None:
        rows += [menu_line(n, k) for k in range(min(12, len(d['menu']) + 1))]
    return rows + [Button('删除', '从栏上拿掉并删除设置', '删除', delete)]


def page_custom(app):
    def new(title, what):
        def go():
            name = B.custom_new(title, **dict(what))
            if not name:
                return app.toast('没能保存')
            if 'menu' in what:
                B.custom_set(name, 'click', 'menu:' + name)
            app.part = name
            if 'parts' in app.pages:
                app.pages['parts'].renew(name)
            GLib.idle_add(app.pages.pop, 'custom', None)
            app.go('parts')
            app.toast('已放到栏的右边，在这里改内容')
        return go

    def show(n):
        def go():
            app.part = n
            if 'parts' in app.pages:
                app.pages['parts'].open(n)
            app.go('parts')
        return go
    mine = B.customs()
    return Page('自己做一个',
        Section('做一个新的', '点一下就放到栏的右边，接着改成自己要的样子'),
        Group(*[Button(t, None, '添加', new(t, d)) for t, d in TEMPLATES]),
        *([Section('做过的'), Group(*[Item(str(d.get('title') or n), n, None, [('去改', show(n), False)], on_click=show(n)) for n, d in mine.items()])] if mine else []),
        Group(Info('命令用您自己的身份运行，和在终端里输入一样，只填自己看得懂的命令。', 50), card=False))


def page_launcher(app):
    def c(path, d=None):
        return (lambda: B.ncfg_get(path, d)), (lambda v: B.ncfg_set(path, v))

    asked = [0.0]

    def forget():
        if time.monotonic() - asked[0] > 5:
            asked[0] = time.monotonic()
            return app.toast('再点一次就清空，找不回来')
        asked[0] = 0.0
        n = B.launcher_forget()
        app.toast('已清空 %d 条' % n if n is not None else '没能清空')
    return Page('启动器',
        Section('启动器', '搜应用、网址、书签、窗口、文件、设置和操作；中文名可以用拼音或首字母，也能直接算数'),
        Group(Switch('在后台等着', '关掉后第一次按快捷键要多等一会儿，也不再记录剪贴板', *c('launcher.enabled', True), True),
              Seg('启动器材质', '可单独为启动器开启通透液态、纯色或 Material', TE.STYLE_CHOICES,
                  lambda: TE.part_style_get('launcher'), lambda v: TE.part_style_set('launcher', v), 'auto'),
              Seg('位置', None, [('upper', '靠上'), ('middle', '居中')], *c('launcher.position', 'upper'), 'upper'),
              Seg('刚打开时', '只有输入框时，按 ↓ 展开常用应用', [('plain', '只有输入框'), ('full', '带常用应用')], *c('launcher.start', 'plain'), 'plain'),
              Switch('结果里带上文件', '关掉后仍可用 . 开头专门搜文件', *c('launcher.files', True), True),
              Choice('搜网页用', '输入 ? 加关键词，或选结果里的最后一项', [('google', 'Google'), ('bing', '必应'), ('baidu', '百度'), ('duckduckgo', 'DuckDuckGo'), ('bilibili', '哔哩哔哩'), ('custom', '自定义 URL…')],
                     *c('launcher.web', 'google'), 'google'),
              Text('自定义搜索引擎地址', '关键词拼在末尾，或用 %s 表示占位，如 https://kagi.com/search?q=%s', *c('launcher.custom_web_url', ''), 'https://…').when(lambda: B.ncfg_get('launcher.web', 'google') == 'custom')),
        Section('搜索源与条数', '按习惯开启或裁剪默认混合搜索的结果来源'),
        Group(Switch('直接访问网址与站内快搜', '输入 baidu.com、localhost:5173 直接访问；支持 gh / bili / zh / bd / arch / fy 等快捷站内搜', *c('launcher.show_url', True), True),
              Switch('搜索浏览器书签', '检索 Chrome / Firefox / Zen 的收藏书签，输入 ! 可专门浏览', *c('launcher.show_browser', True), True),
              Switch('同时包含浏览历史', '开启后也会检索浏览器近期常访记录（默认关闭以保护隐私）', *c('launcher.show_browser_history', False), False).when(lambda: B.ncfg_get('launcher.show_browser', True)),
              Switch('显示计算器与单位换算', '输入算式或 “100 usd to cny” 直接出结果', *c('launcher.show_calc', True), True),
              Switch('结果里包含已打开的窗口', '关掉后仍可用 @ 专门切窗口', *c('launcher.show_windows', True), True),
              Switch('末尾附加网页搜索项', None, *c('launcher.show_web', True), True),
              Step('最多显示应用数', None, 3, 15, *c('launcher.max_apps', 7), 7, suffix=' 个'),
              Step('最多显示文件数', None, 1, 12, *c('launcher.max_files', 4), 4, suffix=' 个')),
        Section('剪贴板历史', '只存文字、只在本机、只有您能读；密码管理器标记过的内容不会存'),
        Group(Switch('记录复制过的文字', '最多 1000 条，输入 ; 查看', *c('launcher.clipboard', True), True),
              Button('清空历史', '删掉以后找不回来', '清空', forget)),
        Group(Info('按键：↓ 展开常用应用，↑↓ 选择，回车打开，Ctrl+回车 另一种方式（如无痕打开网址），Ctrl+Shift+C 复制链接或路径，Ctrl+1–9 快速选择，Esc 清空或关闭。', 54), card=False))


def page_dock(app):
    pinned_g = Group()
    all_apps = sorted(((d, a['name']) for d, a in S.desktop_apps().items() if not a['nodisplay']), key=lambda x: x[1].lower())
    app_names = dict(all_apps)

    def get_pinned():
        v = B.ncfg_get('dock.pinned', B.DOCK)
        return [x for x in v if isinstance(x, str)] if isinstance(v, list) else list(B.DOCK)

    def save_pinned(lst):
        B.ncfg_set('dock.pinned', lst)
        rebuild()

    def move_up(idx):
        def go():
            lst = get_pinned()
            if 0 < idx < len(lst):
                lst[idx - 1], lst[idx] = lst[idx], lst[idx - 1]
                save_pinned(lst)
        return go

    def remove_pin(did):
        def go():
            lst = [x for x in get_pinned() if x != did]
            save_pinned(lst)
            app.toast('已从程序坞移走')
        return go

    def add_pin(did):
        if not did:
            return None
        lst = get_pinned()
        if did not in lst:
            lst.append(did)
            B.ncfg_set('dock.pinned', lst)
            GLib.idle_add(rebuild)
            GLib.idle_add(app.toast, '已固定 %s' % app_names.get(did, did))
        return None

    def rebuild():
        lst = get_pinned()
        rows = []
        for idx, did in enumerate(lst):
            title = app_names.get(did, did.removesuffix('.desktop'))
            acts = ([('上移', move_up(idx), False)] if idx > 0 else []) + [('移除', remove_pin(did), False)]
            rows.append(Item(title, did if title != did else None, None, acts))
        avail = [(d, n) for d, n in all_apps if d not in lst]
        if avail:
            rows.append(Choice('添加固定应用', '选择任意已安装的应用固定到程序坞', avail, lambda: None, add_pin, None, '选择应用'))
        pinned_g.rows = rows or [Info('没有固定应用，程序坞将仅显示运行中的应用。', 44)]
        app.request_draw()

    rebuild()
    dock_on = lambda: bool(B.ncfg_get('dock.enabled', False))
    osd_on = lambda: bool(B.ncfg_get('osd.enabled', True))
    return Page('程序坞与 OSD',
        Section('程序坞', '屏幕下沿的程序图标；开启后可展开外观、动画与固定应用管理'),
        Group(Switch('打开程序坞', None, *C('dock.enabled', False), False),
              Seg('程序坞材质', '可单独为程序坞开启通透液态、纯色或 Material', TE.STYLE_CHOICES,
                  lambda: TE.part_style_get('dock'), lambda v: TE.part_style_set('dock', v), 'auto').when(dock_on),
              Seg('什么时候出现', None, [('auto', '鼠标碰到下沿'), ('always', '一直在')], *C('dock.mode', 'auto'), 'auto').when(dock_on),
              Switch('空白工作区时自动显示', '关闭后空白工作区也会自动隐藏，仅鼠标碰到屏幕下沿时浮出', *C('dock.show_empty', True), True).when(lambda: dock_on() and B.ncfg_get('dock.mode', 'auto') == 'auto'),
              Switch('空白工作区时自动隐藏', '开启后切到空白工作区会自动收起程序坞，移到下沿可再呼出', *C('dock.hide_empty', False), False).when(lambda: dock_on() and B.ncfg_get('dock.mode', 'auto') == 'always'),
              Switch('为程序坞预留底部空间', '开启后平铺窗口会避开程序坞；关闭则浮在窗口上方不占空间', *C('dock.reserve', True), True).when(lambda: dock_on() and B.ncfg_get('dock.mode', 'auto') == 'always'),
              Seg('显示哪些程序', '固定在程序坞的图标一直都在', [('all', '全部'), ('workspace', '当前工作区')], *C('dock.scope', 'all'), 'all').when(dock_on),
              Step('图标大小', None, 28, 80, *C('dock.size', 46), 46, step=2, suffix=' px').when(dock_on),
              Step('图标间距', None, 4, 28, *C('dock.gap', 10), 10, step=2, suffix=' px').when(dock_on),
              Step('悬停放大强度', '0% 为不放大', 0, 80, *C('dock.grow', 42), 42, step=6, suffix='%').when(dock_on),
              Step('移开后隐藏延迟', '防止鼠标刚离开就立刻收起', 10, 200, *C('dock.hide_delay', 45), 45, step=5, fmt=lambda v: '%.2f 秒' % (v / 100)).when(lambda: dock_on() and B.ncfg_get('dock.mode', 'auto') == 'auto')),
        Section('固定应用管理', '按顺序排列在程序坞左侧').when(dock_on),
        pinned_g.when(dock_on),
        Section('音量和亮度弹窗 (OSD)', '按快捷键调节音量或亮度时弹出'),
        Group(Switch('开启 OSD 弹窗', None, *C('osd.enabled', True), True),
              Seg('弹窗材质', '可单独为音量/亮度弹窗开启通透液态、纯色或 Material', TE.STYLE_CHOICES,
                  lambda: TE.part_style_get('osd'), lambda v: TE.part_style_set('osd', v), 'auto').when(osd_on),
              Seg('位置', None, [('bottom', '下面'), ('top', '上面')], *C('osd.position', 'bottom'), 'bottom').when(osd_on),
              Step('显示时长', None, 5, 50, lambda: round(float(B.ncfg_get('osd.seconds', 1.4)) * 10),
                   lambda v: B.ncfg_set('osd.seconds', round(v / 10.0, 1)), 14, step=2, fmt=lambda v: '%.1f 秒' % (v / 10)).when(osd_on),
              Step('弹窗宽度', None, 180, 380, *C('osd.width', 250), 250, step=10, suffix=' px').when(osd_on)),
        on_sync=rebuild)


def page_tools(app):
    key = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'archipel/translate-key'

    def save_key(v):
        v = (v or '').strip()
        if not v:
            return None
        if not v.isascii() or any(ch.isspace() for ch in v):
            return False
        key.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(v)
        return '密钥已保存'

    def drop_key():
        key.unlink(missing_ok=True)
        return '密钥已删除'
    keyed = lambda: B.ncfg_get('ai.source', 'service') == 'service'
    return Page('截图、录屏与 AI',
        Section('截图与录屏', '截图翻译在本机识别文字；录屏保存在 ~/Videos/录屏'),
        Group(Seg('截图翻译目标语言', '自动：中文译成英文，其他语言译成中文', [('auto', '自动'), ('zh', '中文'), ('en', '英文')], *C('snap.to', 'auto'), 'auto'),
              Seg('录屏帧率', None, [(30, '30 fps'), (60, '60 fps')], *C('record.fps', 60), 60),
              Switch('录下电脑声音', '不录麦克风', *C('record.sound', True), True)),
        Section('AI 引擎', '截图翻译与「一句话」(Mod+/) 共用'),
        Group(Seg('AI 来源', '本机 Claude 使用本地账号额度，无需密钥', [('claude', '本机的 Claude'), ('service', '接口和密钥')], *C('ai.source', 'service'), 'service'),
              Seg('Claude 型号', None, [('haiku', 'Haiku，快'), ('sonnet', 'Sonnet，更细')], *C('ai.claude', 'haiku'), 'haiku').when(lambda: not keyed())),
        Group(Info(lambda: '密钥：已填写' if key.exists() else '密钥：还没有填', 40),
              Text('密钥', '兼容 OpenAI 接口的密钥，只存本机 (权限 600)', lambda: '', save_key, '粘贴后按回车或失焦保存', secret=True),
              Text('接口地址', None, *C('snap.url', 'https://api.deepseek.com'), 'https://…'),
              Text('模型', None, *C('snap.model', 'deepseek-flash'), 'deepseek-flash'),
              Button('删除密钥', None, '删除', drop_key)).when(keyed),
        Section('一句话 (Mod+/)', '能本机听懂的指令直接执行，不联网'),
        Group(Switch('听不懂时交给 AI', '仅发送当前句、上下文与音量/亮度等开关状态，不发通知和文件', *C('say.ai', True), True)))


def page_media(app):
    get, set_ = P('pyrider3/media-capsule')
    return Page('媒体胶囊',
        Section('宽度', '标题短的时候会自己变窄，超过最大宽度的标题会滚动').when(face('capsules')),
        Group(Step('最大宽度', None, 96, 720, lambda: get('max_width', 360), lambda v: set_('max_width', v), 360, step=10, suffix=' px'),
              Seg('标题滚动', None, [('never', '不滚动'), ('hover', '悬停时'), ('always', '一直滚动')],
                  lambda: get('title_scroll', 'hover'), lambda v: set_('title_scroll', v), 'hover'),
              Step('滚动速度', '数值越大越快', 8, 60, lambda: get('scroll_speed', 22), lambda v: set_('scroll_speed', v), 22, step=2)).when(face('capsules')),
        Section('频谱'),
        Group(Switch('跟着声音跳动的频谱', '关掉更省电', lambda: get('audio_spectrum', True), lambda v: set_('audio_spectrum', v), True),
              Step('频谱条数', None, 8, 64, lambda: get('audio_spectrum_bands', 20), lambda v: set_('audio_spectrum_bands', v), 20, step=2).when(face('capsules'))))


STYLE_FILE = TE.STYLE_FILE


def page_style(app):
    return CP.page_theme(app)


TRAY = Path.home() / '.local/state/tray-island'


def page_tray(app):
    import cairo
    import json
    import time as _t
    try:
        data = json.loads((TRAY / 'items.json').read_text())
    except (OSError, ValueError):
        data = {}
    items = [i for i in data.get('items', []) if isinstance(i, dict) and i.get('key')]
    state = {'pins': [p for p in data.get('pins', []) if isinstance(p, str)]}
    icons = {}
    for it in items:
        try:
            icons[it['key']] = cairo.ImageSurface.create_from_png(it['png']) if it.get('png') else None
        except (OSError, cairo.Error, MemoryError):
            icons[it['key']] = None
    group = Group()

    def send(cmd, key, to=None):
        try:
            (TRAY / 'island-cmd.json').write_text(json.dumps({'seq': int(_t.time() * 1000), 'cmd': cmd, 'key': key, 'to': to}))
        except OSError:
            pass

    def toggle(key, on):
        if on and key not in state['pins']:
            state['pins'].append(key)
        elif not on and key in state['pins']:
            state['pins'].remove(key)
        send('pin' if on else 'unpin', key)
        rebuild()
        app.toast('已固定到栏上' if on else '已放回托盘')

    def up(key):
        i = state['pins'].index(key)
        if i > 0:
            state['pins'].insert(i - 1, state['pins'].pop(i))
            send('move', key, i - 1)
            rebuild()

    def rebuild():
        by = {i['key']: i for i in items}
        order = [by[k] for k in state['pins'] if k in by] + [i for i in items if i['key'] not in state['pins']]
        group.rows = [AppRow(i['key'], i['title'], (lambda k=i['key']: icons.get(k)), i['key'] in state['pins'], toggle, up,
                             n == 0) for n, i in enumerate(order)]
        app.request_draw()
    rebuild()
    if not items:
        group.rows = [Info('还没有托盘图标的信息：点一下栏上的 ▾ 打开托盘，再回到这里。', 50)]
    return Page('托盘',
        Section('固定到栏上', '打开的应用会显示在 ▾ 和中/英之间；固定的按这里的顺序排列，点向上的箭头往前挪'),
        group,
        Group(Info('在托盘里右键一个应用，第一项也是「固定到栏上」。栏上的图标左键打开应用，右键打开它的菜单。', 50), card=False))


def page_status(app):
    get, set_ = P('local/status-capsule')
    return Page('状态胶囊',
        Section('图标', '蓝牙、Wi-Fi、音量、亮度这四个图标').when(face('capsules')),
        Group(Seg('图标主题', None, [('line', '线条（简洁）'), ('cartoon', '卡通（会动）')],
                  lambda: get('icon_style', 'line'), lambda v: set_('icon_style', v), 'line')).when(face('capsules')),
        Group(Info('滚轮调节鼠标下的那一项；点开后是完整面板。音量面板里的「应用音量」可以给每个应用单独调音量。', 50), card=False))


def page_grok(app):
    get, set_ = P('local/grok-bot')
    return Page('Grok Bot',
        Section('栏上头像'),
        Group(Switch('表情动画', '关掉后头像静止，更省电', lambda: get('animate', True), lambda v: set_('animate', v), True),
              Switch('显示等待你的代理名字', None, lambda: get('show_name', True), lambda v: set_('show_name', v), True),
              Switch('未安装 Grok Bot 时隐藏', None, lambda: get('hide_missing', True), lambda v: set_('hide_missing', v), True)),
        Section('提醒与状态'),
        Group(Switch('代理需要你处理时发通知', None, lambda: get('notify_waiting', True), lambda v: set_('notify_waiting', v), True),
              Step('停止输出多久算空闲', None, 3, 120, lambda: get('working_window', 12), lambda v: set_('working_window', v), 12, suffix=' 秒')),
        Section('聊天面板'),
        Group(Step('显示最近的消息', '条数越少，打开聊天越流畅', 6, 60, lambda: get('chat_messages', 24), lambda v: set_('chat_messages', v), 24, step=6, suffix=' 条'),
              Switch('启动时自动连接本机桥接', '发消息需要它', lambda: get('autostart_bridge', True), lambda v: set_('autostart_bridge', v), True)))


# Sidebar visual section separators (drawn right before these category keys)
SIDE_SEPARATORS = {'look', 'net', 'lock'}

CATEGORIES = [
    ('home', '首页', 'home', [('home', '首页', SP.page_home)]),
    ('look', '外观与风格', 'palette', [('theme', '主题与风格', CP.page_theme), ('wallpaper', '壁纸', page_wallpaper), ('glass', '透明与模糊', page_glass), ('presets', '方案与备份', CP.page_presets)]),
    ('bar', '顶栏', 'bar', [('parts', '组件与排列', Parts), ('bar', '样式与外观', page_bar), ('monitors', '多屏顶栏', CP.page_monitors), ('custom', '自定义组件', page_custom)]),
    ('desktop', '浮岛与工具', 'grid', [('dock', '程序坞与 OSD', page_dock), ('launcher', '启动器', page_launcher), ('noti', '通知', page_notifications), ('tools', '截图、录屏与 AI', page_tools)]),
    ('win', '窗口与工作区', 'window', [('niri', '边框与间距', page_niri), ('rules', '窗口规则', CP.page_rules), *([] if B.UMBRIEL else [('switch', '切换窗口', page_switch)]), ('columns', '排列与鼠标', page_columns), ('motion', '动画与手感', page_motion)]),
    ('net', '网络与蓝牙', 'wifi', [('wifi', 'Wi‑Fi 与网络', SP.page_wifi), ('bt', '蓝牙', SP.page_bt)]),
    ('av', '显示与声音', 'monitor', [('display', '显示与夜间模式', SP.page_display), ('sound', '声音', SP.page_sound)]),
    ('dev', '输入与快捷键', 'keyboard', [('input', '键盘与触控板', SP.page_input), ('shortcuts', '快捷键', CP.page_shortcuts)]),
    ('lock', '锁屏与认证', 'lock', [('lock', '锁屏与认证', CP.page_lock)]),
    ('power', '电源与电池', 'battery', [('power', '电源与电池', SP.page_power)]),
    ('sys', '系统与维护', 'layers', [('defaults', '默认应用', SP.page_defaults), ('startup', '开机启动', SP.page_startup), ('datetime', '日期、语言与天气', SP.page_datetime), ('services', '服务与状态', CP.page_services), ('more', '关于与更多', SP.page_more)]),
]
# names that pages had in former times, and the parts of the bar: `archipel settings clock` opens the page of the parts with the clock
ALIASES = {
    'clock': ('parts', 'clock', '时钟'),
    'notion': ('parts', 'agenda', '日程'),
    'media': ('parts', 'media', '媒体'),
    'hub': ('parts', 'ruler', '窗口和工作区'),
    'tray': ('parts', 'tray', '托盘'),
    'bell': ('parts', 'bell', '通知铃铛'),
    'status': ('parts', 'status', '状态图标'),
    'battery': ('parts', 'battery', '栏上的电量'),
    'grok': ('parts', 'grok', 'Grok Bot'),
    'style': ('theme', ''),
    'we': ('wallpaper', 'we'),
    'extras': ('tools', ''),
    'shot': ('tools', ''),
    'ai': ('tools', ''),
    'diag': ('services', ''),
    'palette': ('theme', ''),
    'colors': ('theme', ''),
    'lockscreen': ('lock', ''),
    'fingerprint': ('lock', ''),
    'fprint': ('lock', ''),
    'auth': ('lock', ''),
    'keybinds': ('shortcuts', ''),
    'profiles': ('presets', ''),
}
