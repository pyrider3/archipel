#!/usr/bin/env python3
"""Desktop settings, in the same visual language as the islands: black, springy, cairo-drawn.

A centered layer-shell window with a sidebar of categories and animated pages; opens/closes with a spring.
"""
import math
import os
import sys
import threading
import time
from pathlib import Path

_LAYER = '/usr/lib/libgtk4-layer-shell.so'
if _LAYER not in os.environ.get('LD_PRELOAD', '') and os.path.exists(_LAYER):
    _env = dict(os.environ, LD_PRELOAD=(_LAYER + ' ' + os.environ.get('LD_PRELOAD', '')).strip())
    _env.setdefault('GSK_RENDERER', 'gl')
    os.execvpe(sys.executable, [sys.executable, str(Path(__file__).resolve().parents[1] / 'islands/kit/run.py')] + sys.argv, _env)
os.environ.setdefault('GSK_RENDERER', 'gl')

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / 'islands/clock-island'))
sys.path.insert(0, str(HERE.parent / 'islands/launcher'))
sys.path.insert(0, str(HERE.parent / 'notifd'))

import cairo  # noqa: E402
import gi  # noqa: E402

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('GdkPixbuf', '2.0')
gi.require_version('Gtk4LayerShell', '1.0')
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402
from gi.repository import Gtk4LayerShell as LS  # noqa: E402

import backend  # noqa: E402
import ds_map
import ds_pages  # noqa: E402
import gfx  # noqa: E402
try:
    import pinyin as _pinyin  # noqa: E402
except Exception:
    _pinyin = None
from clock_island import dl, ease_back  # noqa: E402
from ds_ui import PAD, FoldGroup, Group, Ui  # noqa: E402
from gfx import THEME, Spring, clamp, lerp, rrect  # noqa: E402

PW, PH = 980.0, 740.0
ITEM_H, HEAD_H, GROUP_GAP, SIDE_TOP = 34.0, 24.0, 8.0, 110.0   # sidebar rhythm
SEARCH_Y, SEARCH_H = 62.0, 34.0
SIDE_W = 242.0
CX0 = SIDE_W + 24
CW = PW - CX0 - 28
VIEW_TOP0, VIEW_BOT = 74.0, PH - 14.0
VIEW_TOP = VIEW_TOP0
CAT_H = 36.0                       # sidebar category row
SUB_H = 30.0                       # expanded sub-page row inside sidebar
TAB_Y, TAB_H = 80.0, 32.0
PAD_WIN = 30                       # room around the panel for its shadow
BLACK = (.016, .016, .022)
WINDOW = backend.ncfg_get('settings.window', False) is True     # an ordinary window among the others, instead of a panel
MIN_W, MIN_H, WIDEST = 780, 480, 920.0
if WINDOW:
    PAD_WIN = 0

# Search synonyms so everyday terms & English keywords always hit the right page/item
SYNONYMS = {
    'home': '首页 总览 快捷 方案 最近 dashboard',
    'theme': '外观 主题 深色 浅色 暗色 亮色 夜间模式 色盘 配色 强调色 颜色 材质 黑色岛 通透液态 玻璃 material oled 纯黑 hex 吸管 取色 画框 窗口模式 dark light accent palette color',
    'wallpaper': '壁纸 背景 静态壁纸 动态壁纸 wallpaper engine 幻灯片 轮播 多屏 we',
    'parts': '顶栏 组件 排列 拖动 时钟 日程 媒体 播放器 频谱 刻度尺 工作区 托盘 铃铛 通知 状态 电量 grok bot bar',
    'bar': '顶栏 样式 外观 胶囊 连体玻璃 贴纸 深浅色 大小 缩放 高度 留白 边距 层级 滚轮 字体 bar tone fused',
    'monitors': '多屏 显示器 副屏 布局 monitor output',
    'custom': '自定义组件 脚本 命令 custom widget',
    'glass': '透明 透明度 不透明 模糊 磨砂 毛玻璃 终端 玻璃 blur frost opacity terminal kitty',
    'niri': '边框 描边 间距 圆角 阴影 标题栏 gap radius border shadow csd',
    'rules': '窗口规则 单应用 浮动 平铺 列宽 模糊 圆角 透明度 隐私 录屏隐藏 app-id window rule float',
    'columns': '排列 新窗口 列宽 居中 鼠标 焦点 跟随 左上角 总览 column focus mouse',
    'switch': '切换窗口 alttab wintab alt+tab win+tab mod+tab 立体翻页 玻璃长条 工作区 switcher flip',
    'motion': '动画 物理 果冻 摇晃 速度 缓动 预设 animation wobble physics',
    'noti': '通知 弹窗 气泡 勿扰 静音 声音 铃声 历史 notification dnd',
    'dock': '程序坞 底部栏 任务栏 预留空间 固定应用 osd 音量弹窗 亮度弹窗 dock',
    'launcher': '启动器 搜索 剪贴板 计算器 搜索引擎 launcher clipboard',
    'lock': '锁屏 字绘 hyprlock 模糊 欢迎语 密码 指纹 认证 sudo polkit fprint fingerprint lockscreen auth',
    'tools': '截图 录屏 翻译 ai claude deepseek 密钥 一句话 screenshot record',
    'wifi': 'wifi 网络 无线 热点 vpn 飞行模式 network hotspot',
    'bt': '蓝牙 耳机 鼠标 设备 配对 bluetooth',
    'sound': '声音 音量 扬声器 耳机 麦克风 静音 提示音 audio volume mic',
    'display': '显示 屏幕 亮度 分辨率 刷新率 缩放 旋转 护眼 夜间模式 色温 display brightness nightlight',
    'input': '输入 键盘 触控板 鼠标 自然滚动 速度 重复率 caps 输入法 fcitx5 keyboard touchpad mouse',
    'shortcuts': '快捷键 键位 绑定 录制 热键 keybind shortcut',
    'power': '电源 电池 性能 省电 平衡 充电上限 空闲 息屏 合盖 睡眠 休眠 battery power',
    'presets': '方案 预设 备份 导入 导出 回滚 重置 profile preset backup',
    'services': '服务 状态 重启 监控 守护 诊断 service health watchdog',
    'datetime': '日期 时间 时区 语言 天气 城市 经纬度 date time timezone language weather',
    'defaults': '默认应用 浏览器 打开方式 default app',
    'startup': '开机启动 自启动 自启 systemd startup autostart',
    'more': '关于 系统信息 打印机 账户 显卡 gnome about',
}


def fit(w, h):
    """An ordinary window has the size that it is given: arrange everything in it. True when that has changed."""
    global PW, PH, CW, CX0, VIEW_BOT
    w, h = float(max(w, MIN_W)), float(max(h, MIN_H))
    if (w, h) == (PW, PH):
        return False
    room = w - SIDE_W - 52
    PW, PH, VIEW_BOT, CW = w, h, h - 14.0, min(room, WIDEST)
    CX0 = SIDE_W + 24 + (room - CW) / 2
    return True


def draw_icon(cr, name, cx, cy, s, col):
    cr.save()
    cr.translate(cx, cy)
    cr.set_source_rgba(*col)
    cr.set_line_width(1.6)
    cr.set_line_cap(1)
    cr.set_line_join(1)
    if name == 'image':
        rrect(cr, -s * .5, -s * .4, s, s * .8, s * .12)
        cr.stroke()
        cr.arc(-s * .18, -s * .12, s * .09, 0, math.tau)
        cr.fill()
        cr.move_to(-s * .5, s * .28)
        cr.line_to(-s * .15, s * .02)
        cr.line_to(s * .12, s * .24)
        cr.line_to(s * .26, s * .12)
        cr.line_to(s * .5, s * .32)
        cr.stroke()
    elif name == 'bell':
        cr.move_to(-s * .42, s * .3)
        cr.curve_to(-s * .28, s * .22, -s * .24, s * .06, -s * .24, -s * .12)
        cr.curve_to(-s * .24, -s * .34, -s * .12, -s * .44, 0, -s * .44)
        cr.curve_to(s * .12, -s * .44, s * .24, -s * .34, s * .24, -s * .12)
        cr.curve_to(s * .24, s * .06, s * .28, s * .22, s * .42, s * .3)
        cr.close_path()
        cr.stroke()
        cr.arc(0, s * .44, s * .07, 0, math.tau)
        cr.fill()
    elif name == 'clock':
        cr.arc(0, 0, s * .46, 0, math.tau)
        cr.stroke()
        cr.move_to(0, -s * .26)
        cr.line_to(0, 0)
        cr.line_to(s * .2, s * .12)
        cr.stroke()
    elif name == 'calendar':
        rrect(cr, -s * .46, -s * .4, s * .92, s * .84, s * .12)
        cr.stroke()
        cr.move_to(-s * .46, -s * .12)
        cr.line_to(s * .46, -s * .12)
        cr.stroke()
        for sx in (-.22, .22):
            cr.move_to(s * sx, -s * .52)
            cr.line_to(s * sx, -s * .28)
            cr.stroke()
    elif name == 'play':
        cr.arc(0, 0, s * .46, 0, math.tau)
        cr.stroke()
        cr.move_to(-s * .12, -s * .24)
        cr.line_to(s * .26, 0)
        cr.line_to(-s * .12, s * .24)
        cr.close_path()
        cr.fill()
    elif name == 'window':
        rrect(cr, -s * .48, -s * .4, s * .96, s * .8, s * .12)
        cr.stroke()
        cr.move_to(-s * .48, -s * .14)
        cr.line_to(s * .48, -s * .14)
        cr.stroke()
    elif name == 'bar':
        rrect(cr, -s * .5, -s * .34, s, s * .24, s * .12)
        cr.stroke()
        rrect(cr, -s * .5, s * .06, s * .56, s * .24, s * .12)
        cr.stroke()
    elif name == 'grid':
        for dx in (-1, 1):
            for dy in (-1, 1):
                rrect(cr, dx * s * .24 - s * .17, dy * s * .24 - s * .17, s * .34, s * .34, s * .07)
                cr.stroke()
    elif name == 'palette':
        cr.move_to(s * .08, s * .46)
        cr.curve_to(-s * .5, s * .46, -s * .56, -s * .46, s * .04, -s * .46)
        cr.curve_to(s * .5, -s * .46, s * .58, s * .02, s * .26, s * .1)
        cr.curve_to(s * .06, s * .16, s * .04, s * .3, s * .14, s * .36)
        cr.curve_to(s * .2, s * .42, s * .16, s * .46, s * .08, s * .46)
        cr.stroke()
        for dx, dy in ((-.22, -.08), (-.06, -.26), (.18, -.2)):
            cr.arc(s * dx, s * dy, s * .065, 0, math.tau)
            cr.fill()
    elif name == 'film':
        rrect(cr, -s * .48, -s * .36, s * .96, s * .72, s * .1)
        cr.stroke()
        for dx in (-.34, .34):
            for dy in (-.2, 0, .2):
                cr.rectangle(s * dx - s * .04, s * dy - s * .04, s * .08, s * .08)
        cr.fill()
        cr.move_to(-s * .06, -s * .14)
        cr.line_to(s * .14, 0)
        cr.line_to(-s * .06, s * .14)
        cr.close_path()
        cr.fill()
    elif name == 'music':
        cr.move_to(-s * .1, s * .3)
        cr.line_to(-s * .1, -s * .38)
        cr.line_to(s * .34, -s * .46)
        cr.line_to(s * .34, s * .2)
        cr.stroke()
        for cx_, cy_ in ((-.22, .32), (.22, .22)):
            cr.save()
            cr.translate(s * cx_, s * cy_)
            cr.scale(1.25, 1)
            cr.arc(0, 0, s * .1, 0, math.tau)
            cr.restore()
            cr.fill()
    elif name == 'tray':
        rrect(cr, -s * .48, -s * .38, s * .96, s * .76, s * .14)
        cr.stroke()
        for dx in (-.24, 0, .24):
            rrect(cr, s * dx - s * .08, -s * .08, s * .16, s * .16, s * .04)
            cr.fill()
    elif name == 'sliders':
        for dy, kx in ((-.26, .16), (0, -.18), (.26, .06)):
            cr.move_to(-s * .46, s * dy)
            cr.line_to(s * .46, s * dy)
            cr.stroke()
            cr.arc(s * kx, s * dy, s * .09, 0, math.tau)
            cr.fill()
    elif name == 'bot':
        rrect(cr, -s * .44, -s * .3, s * .88, s * .7, s * .26)
        cr.stroke()
        for dx in (-.16, .16):
            rrect(cr, s * dx - s * .05, -s * .08, s * .1, s * .2, s * .05)
            cr.fill()
        cr.move_to(0, -s * .3)
        cr.line_to(0, -s * .44)
        cr.stroke()
    elif name == 'power':
        cr.arc(0, s * .04, s * .4, -math.pi * .5 + .62, math.pi * 1.5 - .62)
        cr.stroke()
        cr.move_to(0, -s * .48)
        cr.line_to(0, -s * .02)
        cr.stroke()
    elif name == 'cup':
        cr.move_to(-s * .42, -s * .2)
        cr.line_to(-s * .34, s * .36)
        cr.line_to(s * .18, s * .36)
        cr.line_to(s * .26, -s * .2)
        cr.close_path()
        cr.stroke()
        cr.arc(s * .27, s * .04, s * .15, -math.pi * .5, math.pi * .5)
        cr.stroke()
    elif name == 'drop':
        cr.move_to(0, -s * .48)
        cr.curve_to(s * .2, -s * .16, s * .36, 0, s * .36, s * .14)
        cr.arc(0, s * .14, s * .36, 0, math.pi)
        cr.curve_to(-s * .36, 0, -s * .2, -s * .16, 0, -s * .48)
        cr.close_path()
        cr.stroke()
    elif name == 'camera':
        rrect(cr, -s * .48, -s * .26, s * .96, s * .66, s * .14)
        cr.stroke()
        cr.arc(0, s * .07, s * .17, 0, math.tau)
        cr.stroke()
        cr.move_to(-s * .16, -s * .4)
        cr.line_to(s * .16, -s * .4)
        cr.stroke()
    elif name == 'pulse':
        cr.move_to(-s * .5, 0)
        cr.line_to(-s * .22, 0)
        cr.line_to(-s * .1, -s * .34)
        cr.line_to(s * .06, s * .36)
        cr.line_to(s * .18, 0)
        cr.line_to(s * .5, 0)
        cr.stroke()
    elif name == 'search':
        cr.arc(-s * .08, -s * .08, s * .3, 0, math.tau)
        cr.stroke()
        cr.move_to(s * .14, s * .14)
        cr.line_to(s * .42, s * .42)
        cr.stroke()
    elif name == 'wifi':
        for i, r in enumerate((s * .18, s * .36, s * .54)):
            cr.arc(0, s * .32, r, math.pi * 1.22, math.pi * 1.78)
            cr.stroke()
        cr.arc(0, s * .32, s * .07, 0, math.tau)
        cr.fill()
    elif name == 'bluetooth':
        a = s * .45
        cr.move_to(-s * .25, -a * .5)
        cr.line_to(s * .25, a * .5)
        cr.line_to(0, a)
        cr.line_to(0, -a)
        cr.line_to(s * .25, -a * .5)
        cr.line_to(-s * .25, a * .5)
        cr.stroke()
    elif name == 'speaker':
        cr.move_to(-s * .45, -s * .15)
        cr.line_to(-s * .22, -s * .15)
        cr.line_to(s * .05, -s * .4)
        cr.line_to(s * .05, s * .4)
        cr.line_to(-s * .22, s * .15)
        cr.line_to(-s * .45, s * .15)
        cr.close_path()
        cr.stroke()
        cr.arc(s * .05, 0, s * .28, -math.pi * .3, math.pi * .3)
        cr.stroke()
        cr.arc(s * .05, 0, s * .46, -math.pi * .3, math.pi * .3)
        cr.stroke()
    elif name == 'monitor':
        rrect(cr, -s * .5, -s * .4, s, s * .62, s * .1)
        cr.stroke()
        cr.move_to(-s * .2, s * .42)
        cr.line_to(s * .2, s * .42)
        cr.move_to(0, s * .22)
        cr.line_to(0, s * .42)
        cr.stroke()
    elif name == 'keyboard':
        rrect(cr, -s * .52, -s * .3, s * 1.04, s * .6, s * .1)
        cr.stroke()
        for row, y in ((4, -s * .1), (4, s * .06)):
            for k in range(row):
                cr.rectangle(-s * .33 + k * s * .22 - .7, y - .7, 1.4, 1.4)
        cr.fill()
        cr.move_to(-s * .2, s * .18)
        cr.line_to(s * .2, s * .18)
        cr.stroke()
    elif name == 'battery':
        rrect(cr, -s * .5, -s * .26, s * .88, s * .52, s * .1)
        cr.stroke()
        cr.rectangle(s * .4, -s * .1, s * .1, s * .2)
        cr.fill()
        cr.move_to(-s * .02, -s * .17)
        cr.line_to(-s * .16, s * .02)
        cr.line_to(s * .02, s * .02)
        cr.line_to(-s * .1, s * .2)
        cr.stroke()
    elif name == 'apps':
        for gx in (-1, 1):
            for gy in (-1, 1):
                rrect(cr, gx * s * .26 - s * .19, gy * s * .26 - s * .19, s * .38, s * .38, s * .1)
                cr.stroke()
    elif name == 'rocket':
        cr.move_to(0, -s * .52)
        cr.curve_to(s * .3, -s * .3, s * .26, s * .1, s * .16, s * .26)
        cr.line_to(-s * .16, s * .26)
        cr.curve_to(-s * .26, s * .1, -s * .3, -s * .3, 0, -s * .52)
        cr.stroke()
        cr.arc(0, -s * .12, s * .09, 0, math.tau)
        cr.stroke()
        cr.move_to(-s * .07, s * .38)
        cr.line_to(-s * .07, s * .5)
        cr.move_to(s * .07, s * .38)
        cr.line_to(s * .07, s * .5)
        cr.stroke()
    elif name == 'globe':
        cr.arc(0, 0, s * .46, 0, math.tau)
        cr.stroke()
        cr.save()
        cr.scale(.45, 1)
        cr.arc(0, 0, s * .46, 0, math.tau)
        cr.restore()
        cr.stroke()
        cr.move_to(-s * .46, 0)
        cr.line_to(s * .46, 0)
        cr.stroke()
    elif name == 'more':
        for k in (-1, 0, 1):
            cr.arc(k * s * .3, 0, s * .08, 0, math.tau)
            cr.fill()
    elif name == 'home':
        cr.move_to(-s * .5, -s * .02)
        cr.line_to(0, -s * .46)
        cr.line_to(s * .5, -s * .02)
        cr.stroke()
        cr.move_to(-s * .36, -s * .12)
        cr.line_to(-s * .36, s * .42)
        cr.line_to(s * .36, s * .42)
        cr.line_to(s * .36, -s * .12)
        cr.stroke()
        rrect(cr, -s * .1, s * .14, s * .2, s * .28, s * .04)
        cr.stroke()
    elif name == 'moon':
        cr.arc(0, 0, s * .42, math.pi * .3, math.pi * 1.7)
        cr.arc_negative(s * .2, -s * .08, s * .32, math.pi * 1.45, math.pi * .62)
        cr.close_path()
        cr.stroke()
    elif name == 'plane':
        cr.move_to(0, -s * .5)
        cr.line_to(s * .08, -s * .1)
        cr.line_to(s * .5, s * .12)
        cr.line_to(s * .08, s * .04)
        cr.line_to(s * .06, s * .32)
        cr.line_to(s * .2, s * .46)
        cr.line_to(0, s * .4)
        cr.line_to(-s * .2, s * .46)
        cr.line_to(-s * .06, s * .32)
        cr.line_to(-s * .08, s * .04)
        cr.line_to(-s * .5, s * .12)
        cr.line_to(-s * .08, -s * .1)
        cr.close_path()
        cr.stroke()
    elif name == 'leaf':
        cr.move_to(-s * .4, s * .4)
        cr.curve_to(-s * .5, -s * .3, s * .1, -s * .5, s * .45, -s * .45)
        cr.curve_to(s * .5, s * .1, s * .1, s * .5, -s * .4, s * .4)
        cr.stroke()
        cr.move_to(-s * .4, s * .4)
        cr.line_to(s * .15, -s * .15)
        cr.stroke()
    elif name == 'lock':
        rrect(cr, -s * .38, -s * .06, s * .76, s * .52, s * .12)
        cr.stroke()
        cr.arc(0, -s * .06, s * .24, math.pi, 0)
        cr.stroke()
        cr.arc(0, s * .19, s * .07, 0, math.tau)
        cr.fill()
    elif name == 'shortcut':
        rrect(cr, -s * .46, -s * .46, s * .34, s * .34, s * .09)
        rrect(cr, s * .12, -s * .46, s * .34, s * .34, s * .09)
        rrect(cr, -s * .46, s * .12, s * .34, s * .34, s * .09)
        rrect(cr, s * .12, s * .12, s * .34, s * .34, s * .09)
        cr.stroke()
        rrect(cr, -s * .14, -s * .14, s * .28, s * .28, s * .04)
        cr.stroke()
    elif name == 'layers':
        cr.move_to(0, -s * .46)
        cr.line_to(s * .48, -s * .2)
        cr.line_to(0, s * .06)
        cr.line_to(-s * .48, -s * .2)
        cr.close_path()
        cr.stroke()
        for dy in (s * .18, s * .36):
            cr.move_to(-s * .46, dy - s * .14)
            cr.line_to(0, dy + s * .1)
            cr.line_to(s * .46, dy - s * .14)
            cr.stroke()
    elif name == 'sparkle':
        cr.move_to(0, -s * .48)
        cr.curve_to(s * .06, -s * .1, s * .1, -s * .06, s * .48, 0)
        cr.curve_to(s * .1, s * .06, s * .06, s * .1, 0, s * .48)
        cr.curve_to(-s * .06, s * .1, -s * .1, s * .06, -s * .48, 0)
        cr.curve_to(-s * .1, -s * .06, -s * .06, -s * .1, 0, -s * .48)
        cr.close_path()
        cr.stroke()
    else:
        rrect(cr, -s * .48, -s * .38, s * .96, s * .64, s * .14)
        cr.stroke()
        cr.move_to(-s * .12, s * .26)
        cr.line_to(-s * .26, s * .46)
        cr.line_to(s * .08, s * .26)
        cr.stroke()
    cr.restore()


class App:
    def __init__(self, app):
        self.app = app
        self.ui = Ui(self.apply)
        self.ui.icon = draw_icon
        self.t = 0.0
        self.open_sp = Spring(0, omega=17, zeta=.72)
        self.closing = False
        # sidebar = expandable categories; sub-pages live right under the active category (no wrapping top tabs).
        self.cats = ds_pages.CATEGORIES            # [(cat_key, title, icon, [(page_key, tab_label, builder)])]
        self.flat, self.cat_of = [], []
        for ci, (_ck, _ct, cicon, subs) in enumerate(self.cats):
            for key, tab, b in subs:
                self.flat.append((key, tab, cicon, b))
                self.cat_of.append(ci)
        self.last_sub = {}
        self._tab_cache = {}
        want, self.part = self.find(os.environ.get('DS_PAGE') or '')
        self.cur = next((i for i, f in enumerate(self.flat) if f[0] == want), 0)
        self.prev_cur = None
        self.pages = {}
        self._start_scroll = float(os.environ.get('DS_SCROLL', '0') or 0)
        self.page_t = Spring(1, omega=18, zeta=.9)
        self.cat_exp = [Spring(1.0 if ci == self.cat_of[self.cur] else 0.0, omega=24, zeta=.85) for ci in range(len(self.cats))]
        self.hl = Spring(self.cat_of[self.cur], omega=22, zeta=.75)
        self.tab_sp = Spring(self._sub_index(self.cur), omega=24, zeta=.8)
        self.hist = [(self.cur, self.part)]
        self.hist_i = 0
        self.drag_row = None
        self.scroll_drag = None
        self.sbar_rect = None
        self.side_scroll = Spring(0, omega=18, zeta=.95)
        self.side_target = 0.0
        self.side_total = 0.0
        self.side_ys = []
        self.hover_side = None
        self.pointer = None
        self._cursor = 'default'
        self._entry_light = None
        self._css = None
        self.toast_msg = None
        self.toast_sp = Spring(0, omega=22, zeta=.7)
        self.toast_until = 0.0
        self.toast_undo = None
        self.zones_side = []
        self.frame_tick = None
        self._fl = None
        self._busy = True
        self.thumb_queue = set()
        self.searching = False
        self.query = ''
        self.search_page = None
        self.search_hits = []
        self.search_sel = 0
        self.index = []
        self._idx_pos = 0
        self.indexed = 0.0
        self.win = self.catcher = None
        self._build()
        GLib.timeout_add(350, self._start_bg_index)

    @staticmethod
    def find(key):
        """(the page of this name, what is to be chosen on it): pages of former times still have their names."""
        page, part, *_ = ds_pages.ALIASES.get(key, (key, ''))
        return page, part

    def go(self, key, part='', flash_title=''):
        """Open a page by its name (supports aliases, sub-parts, and optional row highlight)."""
        page, alias_part = self.find(key)
        part = part or alias_part
        i = next((n for n, x in enumerate(self.flat) if x[0] == page), None)
        if i is None:
            return
        if part:
            self.part = part
        self.select(i, record=True, part=part)
        pg = self.page(i)
        if part and hasattr(pg, 'open'):
            pg.open(part)
        if flash_title:
            self._scroll_to_title(pg, flash_title)
        self.request_draw()

    def _scroll_to_title(self, pg, title):
        """Find a row matching `title` on `pg` (unfolding any FoldGroup), scroll to it, and flash it."""
        y = 0.0
        for it in pg.items:
            if isinstance(it, Group):
                if isinstance(it, FoldGroup):
                    ry = y + it.header_h
                    for r in it.rows:
                        if getattr(r, 'title', None) == title:
                            it.open = True
                            it.sp['o'].snap(1.0)
                            pg.target = max(0.0, ry - 50)
                            self.ui.flash = (r, time.monotonic() + 1.8)
                            GLib.timeout_add(1900, lambda: self.start_frames() or False)
                            return
                        ry += r.h
                else:
                    ry = y
                    for r in it.rows:
                        if getattr(r, 'title', None) == title:
                            pg.target = max(0.0, ry - 50)
                            self.ui.flash = (r, time.monotonic() + 1.8)
                            GLib.timeout_add(1900, lambda: self.start_frames() or False)
                            return
                        ry += r.h
                y += it.h + 14
            else:
                y += it.h

    def can_back(self):
        return self.hist_i > 0

    def can_forward(self):
        return self.hist_i < len(self.hist) - 1

    def back(self):
        if not self.can_back():
            return
        self.hist_i -= 1
        i, part = self.hist[self.hist_i]
        self.part = part
        self.select(i, record=False)
        pg = self.page(i)
        if part and hasattr(pg, 'open'):
            pg.open(part)
        self.start_frames()

    def forward(self):
        if not self.can_forward():
            return
        self.hist_i += 1
        i, part = self.hist[self.hist_i]
        self.part = part
        self.select(i, record=False)
        pg = self.page(i)
        if part and hasattr(pg, 'open'):
            pg.open(part)
        self.start_frames()

    def toggle_window_mode(self):
        new_mode = not WINDOW
        backend.ncfg_set('settings.window', new_mode)
        self.reopen()

    # -------------------------------------------------------------- windows
    def _build_catcher(self):
        catcher = Gtk.Window(application=self.app)
        catcher.set_decorated(False)
        catcher.add_css_class('ds-catcher')
        LS.init_for_window(catcher)
        LS.set_layer(catcher, LS.Layer.TOP)
        LS.set_namespace(catcher, 'desk-settings-catcher')
        for e in (LS.Edge.TOP, LS.Edge.RIGHT, LS.Edge.BOTTOM, LS.Edge.LEFT):
            LS.set_anchor(catcher, e, True)
        LS.set_exclusive_zone(catcher, -1)
        LS.set_keyboard_mode(catcher, LS.KeyboardMode.NONE)
        blank = Gtk.Box(hexpand=True, vexpand=True)
        click = Gtk.GestureClick()
        click.connect('pressed', lambda g, n, x, y: self.close())
        blank.add_controller(click)
        catcher.set_child(blank)
        self.catcher = catcher

    def _build(self):
        win = Gtk.Window(application=self.app, title='桌面设置')
        win.set_decorated(False)
        win.add_css_class('ds-win')
        if WINDOW:
            self.open_sp.snap(1)                         # niri has its own animation for a window that opens
            self.scheme = Gio.Settings.new('org.gnome.desktop.interface')
            self.scheme.connect('changed::color-scheme', lambda *_a: self.start_frames())
            gfx.flat(self._light())
            win.connect('map', self._name)
            win.connect('close-request', lambda _w: self.app.quit() or True)
        else:
            self._build_catcher()
            LS.init_for_window(win)
            LS.set_layer(win, LS.Layer.OVERLAY)
            LS.set_namespace(win, 'desk-settings')
            LS.set_exclusive_zone(win, -1)
            LS.set_keyboard_mode(win, LS.KeyboardMode.ON_DEMAND)
        w, h = int(PW + 2 * PAD_WIN), int(PH + 2 * PAD_WIN)
        win.set_default_size(w, h)
        da = Gtk.DrawingArea()
        da.set_content_width(MIN_W if WINDOW else w)
        da.set_content_height(MIN_H if WINDOW else h)
        da.set_draw_func(self.draw)
        motion = Gtk.EventControllerMotion()
        motion.connect('motion', self._on_motion)
        motion.connect('leave', self._on_leave)
        da.add_controller(motion)
        click = Gtk.GestureClick()
        click.set_button(1)
        click.connect('pressed', self._on_press)
        da.add_controller(click)
        rc = Gtk.GestureClick()
        rc.set_button(3)
        rc.connect('pressed', lambda g, n, x, y: self.close())
        if not WINDOW:
            da.add_controller(rc)
        # Mouse side buttons (8=Back, 9=Forward)
        for btn, fn in ((8, self.back), (9, self.forward)):
            mb = Gtk.GestureClick()
            mb.set_button(btn)
            mb.connect('pressed', lambda g, n, x, y, f=fn: f())
            da.add_controller(mb)
        drag = Gtk.GestureDrag()
        drag.set_button(1)
        drag.connect('drag-begin', self._drag_begin)
        drag.connect('drag-update', self._drag_update)
        drag.connect('drag-end', self._drag_end)
        da.add_controller(drag)
        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect('scroll', self._on_scroll)
        da.add_controller(scroll)
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._on_key)
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        win.add_controller(keys)
        overlay = Gtk.Overlay()
        overlay.set_child(da)
        entry = Gtk.Entry()
        entry.add_css_class('ds-entry')
        entry.set_halign(Gtk.Align.START)
        entry.set_valign(Gtk.Align.START)
        entry.set_visible(False)
        entry.connect('activate', self._entry_commit)
        entry.connect('changed', self._entry_changed)
        overlay.add_overlay(entry)
        self.entry, self.entry_row = entry, None
        self.capture_row = None
        self.ui.edit_cb = self.open_entry
        self.ui.capture_cb = self.start_capture
        win.set_child(overlay)
        self._css = Gtk.CssProvider()
        self._sync_entry_css(WINDOW and self._light())
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self._css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.win, self.da = win, da
        if self._start_scroll:
            pg0 = self.page(self.cur)
            pg0.target = self._start_scroll
            pg0.scroll.snap(self._start_scroll)
        THEME.refresh(force=True)
        if not WINDOW:
            gfx.glass_prepare()
            self.catcher.present()
        self.win.present()
        self.start_frames()

    def _sync_entry_css(self, light):
        light = bool(light)
        if light == self._entry_light or self._css is None:
            return
        self._entry_light = light
        bg = 'rgba(0,0,0,0.08)' if light else 'rgba(255,255,255,0.12)'
        fg = '#1c1c20' if light else '#ffffff'
        self._css.load_from_string(
            'window.ds-win { background: transparent; } window.ds-catcher { background: rgba(0,0,0,0.01); } '
            'entry.ds-entry { background: %s; color: %s; caret-color: %s; border: none; border-radius: 12px; '
            'padding: 0 12px; font-size: 13.5px; min-height: 0; box-shadow: none; outline: none; }' % (bg, fg, fg)
        )

    def _light(self):
        return self.scheme.get_string('color-scheme') != 'prefer-dark'

    @staticmethod
    def _name(win):
        """The name by which docks and window rules know this window: that of its .desktop file."""
        try:
            gi.require_version('GdkWayland', '4.0')
            from gi.repository import GdkWayland  # noqa: F401
            win.get_surface().set_application_id('archipel-settings')
        except (ValueError, ImportError, AttributeError):
            pass

    def reopen(self):
        """Start again on this page, as the other kind of window: see main()."""
        self.again = self.flat[self.cur][0]
        self.app.quit()
        return False

    again = None

    def close(self):
        if WINDOW:
            self.app.quit()
        elif not self.closing:
            self.closing = True
            self.start_frames()

    def start_frames(self):
        if self.frame_tick is None:
            self._fl = None
            self.frame_tick = self.da.add_tick_callback(self._frame)

    def request_draw(self):
        GLib.idle_add(self.start_frames)

    # ---------------------------------------------------------------- data
    def page(self, i):
        if i == -1:
            return self.search_page
        key, title, icon, builder = self.flat[i]
        if key not in self.pages:
            self.pages[key] = builder(self)
            if self.part and hasattr(self.pages[key], 'open') and i == self.cur:
                self.pages[key].open(self.part)
        return self.pages[key]

    def apply(self, title, set_, value, old_get, set_back):
        old = old_get()
        cur_key, cur_title = self.flat[self.cur][0], self.flat[self.cur][1]
        pg = self.pages.get(cur_key)
        cur_part = getattr(pg, 'part', '') if pg is not None else ''

        def work():
            ok = set_(value)
            if ok is None:          # the setter reports its own result (e.g. "已连接到 …")
                return
            if ok and cur_key != 'home':
                backend.recent_push(title, cur_key, cur_title, cur_part)
            GLib.idle_add(self.toast, '%s 已更改' % title if ok else '%s 修改失败' % title,
                          (lambda: self._undo(set_, old, set_back)) if ok else None)
        threading.Thread(target=work, daemon=True).start()

    def _undo(self, set_, old, set_back):
        set_back(old)
        threading.Thread(target=lambda: set_(old), daemon=True).start()
        self.toast('已撤销')
        self.start_frames()

    def toast(self, msg, undo=None):
        self.toast_msg, self.toast_undo = msg, undo
        self.toast_until = time.monotonic() + (4.0 if undo else 2.2)
        self.toast_sp.t = 1.0
        self.start_frames()
        return False

    def load_thumb(self, path, store):
        def work():
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 420, 260, True)
                surf = gfx._surface_from_pixbuf(pb)
            except Exception:
                surf = None
            store[path] = surf
            GLib.idle_add(self.start_frames)
        threading.Thread(target=work, daemon=True).start()

    # --------------------------------------------------------------- frames
    def _frame(self, widget, clock):
        now = clock.get_frame_time() / 1e6
        gap = .0155 if getattr(self, '_busy', True) else .033              # settled: only the glass flows
        if self._fl and now - self._fl < gap:
            return GLib.SOURCE_CONTINUE
        dt_ = min(.05, now - self._fl) if self._fl else 1 / 60
        self._fl = now
        THEME.refresh()
        self.ui.txt, self.ui.accent = THEME.text, THEME.accent
        self.t += dt_
        self.open_sp.t = 0.0 if self.closing else 1.0
        self.open_sp.z, self.open_sp.o = (.9, 26.0) if self.closing else (.72, 17.0)
        self.hl.t = float(self.cat_of[self.cur])
        self.tab_sp.t = float(self._sub_index(self.cur))
        cur_ci = self.cat_of[self.cur]
        for ci, esp in enumerate(self.cat_exp):
            esp.t = 1.0 if (ci == cur_ci and len(self.cats[ci][3]) > 1) else 0.0
        busy = False
        self.side_target = max(0.0, min(self.side_target, self._side_limit()))
        self.side_scroll.t = self.side_target
        sps = [self.open_sp, self.page_t, self.hl, self.toast_sp, self.side_scroll, self.tab_sp] + self.cat_exp
        pg = self.page(self.shown())
        view_h = max(40.0, VIEW_BOT - self.vtop(self.shown()) - pg.pinned_height())
        pg.target = max(0.0, min(pg.target, max(0.0, pg.height() - view_h)))
        pg.scroll.t = pg.target
        sps.append(pg.scroll)
        for r in pg.rows():
            sps.extend(r.sp.values())
        if self.prev_cur is not None:
            sps.append(self.page(self.prev_cur).scroll)
        for sp in sps:
            sp.step(dt_)
            busy = busy or not sp.settled
        if time.monotonic() > self.toast_until and self.toast_sp.t == 1.0:
            self.toast_sp.t = 0.0
        if self.prev_cur is not None and self.page_t.settled and self.page_t.x >= .999:
            self.prev_cur = None
        self.da.queue_draw()
        if self.closing and self.open_sp.x < .01 and self.open_sp.settled:
            self.app.quit()
            return GLib.SOURCE_REMOVE
        self._busy = busy or self.closing
        busy = busy or gfx.flowing()
        if not busy and self.pointer is None and time.monotonic() > self.toast_until:
            self.frame_tick = None
            return GLib.SOURCE_REMOVE
        if not busy and not self._motion_recent():
            self.frame_tick = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    _last_motion = 0.0

    def _motion_recent(self):
        return time.monotonic() - self._last_motion < .25 or time.monotonic() < self.toast_until

    # ----------------------------------------------------------------- draw
    def draw(self, area, cr, W, H):
        if WINDOW:
            is_lt = self._light()
            self._sync_entry_css(is_lt)
            ground = gfx.flat(is_lt)
            cr.set_source_rgb(*ground)
            cr.paint()
            if fit(W, H):
                self._tab_cache.clear()
                if self.entry_row not in (None, 'search'):
                    self.close_entry()
            if gfx.changing():
                self.start_frames()
        else:
            self._sync_entry_css(gfx.is_light())
        cr = gfx.skin(cr, None if WINDOW else area)
        try:
            self._draw(cr)
        except Exception:
            import traceback
            try:
                (HERE / 'error.txt').write_text(traceback.format_exc())
            except OSError:
                pass
        if self.ui.cursor != self._cursor:
            self._cursor = self.ui.cursor
            try:
                self.da.set_cursor_from_name(self._cursor)
            except Exception:
                pass

    def _draw(self, cr):
        o = clamp(self.open_sp.x, 0, 1.15)
        a = clamp(self.open_sp.x * 1.6)
        if a < .01:
            return
        cr.translate(PAD_WIN + PW / 2, PAD_WIN + PH / 2)
        sc = .93 + .07 * min(1.1, o)
        cr.scale(sc, sc)
        cr.translate(-PW / 2, -PH / 2)
        gfx.fade_begin(cr, a)
        if not WINDOW:
            gfx.shadow(cr, 0, 0, PW, PH, 34, 1.6, 12)
            rrect(cr, 0, 0, PW, PH, 34)
            gfx.glass_origin(((gfx._glass.get('lw') or 1755.0) - (PW + 2 * PAD_WIN)) / 2, ((gfx._glass.get('lh') or 1097.0) - (PH + 2 * PAD_WIN)) / 2)
            gfx.panel_fill(cr, BLACK, .07)
        cr.save()
        rrect(cr, 0, 0, PW, PH, 0 if WINDOW else 34)
        cr.clip()
        ui = self.ui
        txt, acc = ui.txt, ui.accent
        ui.zones = []
        ui.open_choices = []
        ui.cursor = 'default'
        self.zones_side = []
        self.sbar_rect = None
        p = self.pointer
        ui.pointer = p
        # ---- sidebar
        cr.set_source_rgba(*txt, .035)
        cr.rectangle(0, 0, SIDE_W, PH)
        cr.fill()
        dl(cr, gfx.text_layout('桌面设置', 17, True), 24, 22, (*txt, 1))
        # search pill (click or just start typing)
        shot = p is not None and 12 <= p[0] - PAD_WIN <= SIDE_W - 12 and SEARCH_Y <= p[1] - PAD_WIN <= SEARCH_Y + SEARCH_H
        if shot:
            ui.cursor = 'text'
        rrect(cr, 12, SEARCH_Y, SIDE_W - 24, SEARCH_H, 12)
        cr.set_source_rgba(*txt, .13 if (shot or self.searching) else .07)
        cr.fill()
        draw_icon(cr, 'search', 30, SEARCH_Y + SEARCH_H / 2, 14.5, (*txt, .55))
        if not self.entry.get_visible() or self.entry_row != 'search':
            dl(cr, gfx.make_layout(self.query or '搜索设置 (拼音/英文)', 12.5, False, width=SIDE_W - 84, lines=1), 46, SEARCH_Y + 8,
               (*txt, .9 if self.query else .4))
        self.zones_side.append(('search', 12, SEARCH_Y, SIDE_W - 24 - (26 if self.query else 0), SEARCH_H))
        if self.query:
            scx, scy = SIDE_W - 26, SEARCH_Y + SEARCH_H / 2
            schot = p is not None and abs(p[0] - PAD_WIN - scx) < 13 and abs(p[1] - PAD_WIN - scy) < 13
            if schot:
                ui.cursor = 'pointer'
            cr.arc(scx, scy, 9.5, 0, math.tau)
            cr.set_source_rgba(*txt, .2 if schot else .1)
            cr.fill()
            cr.set_source_rgba(*txt, .85)
            cr.set_line_width(1.4)
            cr.set_line_cap(1)
            for a_, b_ in ((-3, -3), (-3, 3)):
                cr.move_to(scx + a_, scy + b_)
                cr.line_to(scx - a_, scy - b_)
            cr.stroke()
            self.zones_side.append(('clear_search', scx - 13, scy - 13, 26, 26))
        # ---- expandable accordion categories
        side_bot = PH - 34.0
        cr.save()
        cr.rectangle(0, SIDE_TOP - 4, SIDE_W, side_bot - (SIDE_TOP - 4))
        cr.clip()
        iy = SIDE_TOP - self.side_scroll.x
        cur_ci = self.cat_of[self.cur]
        seps = getattr(ds_pages, 'SIDE_SEPARATORS', ())
        self.side_ys = []
        for ci, (ck, ctitle, icon, subs) in enumerate(self.cats):
            if ck in seps:
                sep_y = iy + 4.5
                if SIDE_TOP - 4 <= sep_y <= side_bot:
                    cr.set_source_rgba(*txt, .09)
                    cr.set_line_width(1)
                    cr.move_to(20, sep_y)
                    cr.line_to(SIDE_W - 20, sep_y)
                    cr.stroke()
                iy += 10.0
            self.side_ys.append(iy + self.side_scroll.x)
            is_cur_cat = (ci == cur_ci) and not self.searching
            has_subs = len(subs) > 1
            exp = clamp(self.cat_exp[ci].x, 0, 1) if has_subs else 0.0
            in_view = iy + CAT_H >= SIDE_TOP - 6 and iy <= side_bot + 6
            hot = in_view and p is not None and 10 <= p[0] - PAD_WIN <= SIDE_W - 10 and max(SIDE_TOP - 4, iy) <= p[1] - PAD_WIN <= min(side_bot, iy + CAT_H - 4)
            if hot:
                ui.cursor = 'pointer'
            if in_view:
                self.zones_side.append((('cat', ci), 10, max(SIDE_TOP - 4, iy), SIDE_W - 20, max(0.0, min(side_bot, iy + CAT_H - 4) - max(SIDE_TOP - 4, iy))))
                if is_cur_cat and not has_subs:
                    rrect(cr, 10, iy, SIDE_W - 20, CAT_H - 4, 11)
                    cr.set_source_rgba(*acc, .24)
                    cr.fill()
                elif is_cur_cat:
                    rrect(cr, 10, iy, SIDE_W - 20, CAT_H - 4, 11)
                    cr.set_source_rgba(*acc, .13)
                    cr.fill()
                elif hot:
                    rrect(cr, 10, iy, SIDE_W - 20, CAT_H - 4, 11)
                    cr.set_source_rgba(*txt, .06)
                    cr.fill()
                col = (*(acc if is_cur_cat else txt), .98 if is_cur_cat else (.82 if hot else .68))
                draw_icon(cr, icon, 32, iy + (CAT_H - 4) / 2, 16.5, col)
                dl(cr, gfx.text_layout(ctitle, 14, is_cur_cat), 52, iy + (CAT_H - 4) / 2 - 9.5, col)
                if has_subs:
                    # subtle rotating chevron
                    cx_, cy_ = SIDE_W - 24, iy + (CAT_H - 4) / 2
                    cr.save()
                    cr.translate(cx_, cy_)
                    cr.rotate(math.pi * .5 * exp)
                    cr.set_source_rgba(*col[:3], .55 if is_cur_cat else .32)
                    cr.set_line_width(1.5)
                    cr.set_line_cap(1)
                    cr.move_to(-2.5, -4)
                    cr.line_to(2.5, 0)
                    cr.line_to(-2.5, 4)
                    cr.stroke()
                    cr.restore()
            iy += CAT_H
            if has_subs and exp > .01:
                sub_total = len(subs) * SUB_H * exp
                cr.save()
                cr.rectangle(0, max(SIDE_TOP - 4, iy), SIDE_W, max(0.0, min(side_bot, iy + sub_total) - max(SIDE_TOP - 4, iy)))
                cr.clip()
                # subtle left guide line
                cr.set_source_rgba(*txt, .1 * exp)
                cr.set_line_width(1.5)
                cr.move_to(31.5, iy + 4)
                cr.line_to(31.5, iy + sub_total - 8)
                cr.stroke()
                first_fi = self.cat_of.index(ci)
                for j, (_sk, slabel, _sb) in enumerate(subs):
                    fi = first_fi + j
                    sy = iy + j * SUB_H
                    s_cur = (fi == self.cur) and not self.searching
                    s_in = sy + SUB_H >= SIDE_TOP - 4 and sy <= side_bot + 4
                    shot_ = s_in and exp > .7 and p is not None and 24 <= p[0] - PAD_WIN <= SIDE_W - 10 and max(SIDE_TOP - 4, sy) <= p[1] - PAD_WIN <= min(side_bot, sy + SUB_H - 3)
                    if shot_:
                        ui.cursor = 'pointer'
                    if s_in and exp > .5:
                        y0_ = max(SIDE_TOP - 4, sy)
                        y1_ = min(side_bot, sy + SUB_H - 3)
                        if y1_ > y0_:
                            self.zones_side.append((('tab', fi), 24, y0_, SIDE_W - 34, y1_ - y0_))
                    if s_cur:
                        rrect(cr, 38, sy + 1, SIDE_W - 48, SUB_H - 5, 9)
                        cr.set_source_rgba(*acc, .24 * exp)
                        cr.fill()
                        # accent pill on guide rail
                        rrect(cr, 30, sy + 6, 3, SUB_H - 15, 1.5)
                        cr.set_source_rgba(*acc, exp)
                        cr.fill()
                    elif shot_:
                        rrect(cr, 38, sy + 1, SIDE_W - 48, SUB_H - 5, 9)
                        cr.set_source_rgba(*txt, .06 * exp)
                        cr.fill()
                    scol = (*(acc if s_cur else txt), exp * (.98 if s_cur else (.85 if shot_ else .62)))
                    dl(cr, gfx.make_layout(slabel, 13, s_cur, width=SIDE_W - 64, lines=1), 48, sy + 5.5, scol)
                cr.restore()
                iy += sub_total + 4 * exp
        self.side_total = (iy + self.side_scroll.x) - SIDE_TOP + 8
        cr.restore()
        hint = gfx.make_layout('直接打字搜索 · Alt+← 返回', 11, False, width=SIDE_W - 40, lines=1)
        dl(cr, hint, 22, PH - 26, (*txt, .3))
        # ---- window mode toggle pill & close button (top-right)
        cbx, cby = PW - 34, 28.0
        chot = p is not None and abs(p[0] - PAD_WIN - cbx) < 16 and abs(p[1] - PAD_WIN - cby) < 16
        if chot:
            ui.cursor = 'pointer'
        cr.arc(cbx, cby, 13, 0, math.tau)
        cr.set_source_rgba(*txt, .16 if chot else .07)
        cr.fill()
        cr.set_source_rgba(*txt, .85 if chot else .55)
        cr.set_line_width(1.6)
        cr.set_line_cap(1)
        for a_, b_ in ((-4.5, -4.5), (-4.5, 4.5)):
            cr.move_to(cbx + a_, cby + b_)
            cr.line_to(cbx - a_, cby - b_)
        cr.stroke()
        self.zones_side.append(('close', cbx - 16, cby - 16, 32, 32))
        # Window/Overlay quick toggle pill right beside Close
        wlabel = '切回悬浮' if WINDOW else '独立窗口'
        wlay = gfx.text_layout(wlabel, 11.5, True)
        wlw, wlh = gfx.text_size(wlay)
        ww = wlw + 22
        wx, wy = cbx - 22 - ww, cby - 13
        whot = p is not None and wx <= p[0] - PAD_WIN <= wx + ww and wy <= p[1] - PAD_WIN <= wy + 26
        if whot:
            ui.cursor = 'pointer'
        rrect(cr, wx, wy, ww, 26, 13)
        cr.set_source_rgba(*txt, .15 if whot else .07)
        cr.fill()
        dl(cr, wlay, wx + 11, cby - wlh / 2, (*txt, .85 if whot else .6))
        self.zones_side.append(('winmode', wx, wy, ww, 26))
        # ---- header: back/forward, breadcrumb & page title
        self._draw_header(cr)
        # ---- content
        pt = clamp(self.page_t.x)
        self._draw_page(cr, self.shown(), 1.0 if self.prev_cur is None else pt, (1 - pt) * 16 if self.prev_cur is not None else 0.0, True)
        if self.prev_cur is not None and pt < .98:
            self._draw_page(cr, self.prev_cur, 1 - pt, -pt * 12, False)
        # ---- toast
        ts = clamp(self.toast_sp.x)
        if ts > .01 and self.toast_msg:
            lay = gfx.text_layout(self.toast_msg, 13.5, True)
            lw, lh = gfx.text_size(lay)
            undo = self.toast_undo is not None
            ul = gfx.text_layout('撤销', 13.5, True)
            uw = gfx.text_size(ul)[0] + 24 if undo else 0
            w = lw + 40 + uw
            x0 = CX0 + (CW - w) / 2
            y0 = PH - 70 + (1 - ts) * 30
            cr.push_group()
            ds_map.plain(cr, True)                         # always dark, also in a light window
            gfx.shadow(cr, x0, y0, w, 44, 22, 1.2, 6)
            rrect(cr, x0, y0, w, 44, 22)
            cr.set_source_rgb(.09, .1, .13)
            cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, .1)
            cr.set_line_width(1)
            cr.stroke()
            ds_map.write(cr, lay, x0 + 20, y0 + 22 - lh / 2, (1, 1, 1, .95))
            if undo:
                hot = p is not None and x0 + w - uw - 6 <= p[0] - PAD_WIN <= x0 + w and y0 <= p[1] - PAD_WIN <= y0 + 44
                self.zones_side.append(('undo', x0 + w - uw - 6, y0, uw + 6, 44))
                ds_map.write(cr, ul, x0 + w - uw + 8, y0 + 22 - lh / 2, (*[min(1.0, v + .22) for v in acc], 1))
            ds_map.plain(cr, False)
            cr.pop_group_to_source()
            cr.paint_with_alpha(ts)
        cr.restore()
        gfx.fade_end(cr, a)

    def _draw_page(self, cr, i, alpha, dy, live):
        pg = self.page(i)
        ui = self.ui
        txt = ui.txt
        cr.push_group()
        VIEW_TOP = self.vtop(i)
        if i == -1:
            dl(cr, gfx.text_layout(pg.title, 22, True), CX0, 26 + dy, (*txt, 1))
        # pointer in content coordinates
        saved = ui.pointer
        if saved is not None:
            ui.pointer = (saved[0] - PAD_WIN, saved[1] - PAD_WIN)
        keep = ui.zones
        if not live:
            ui.zones = []
        # sticky pinned header (e.g., BarMap)
        pin_h = pg.pinned_height()
        if pg.pinned:
            cr.save()
            cr.rectangle(CX0 - 14, VIEW_TOP, CW + 28, pin_h)
            cr.clip()
            ui.clip_top, ui.clip_bot = VIEW_TOP, VIEW_TOP + pin_h
            ui.view_top, ui.view_bottom = VIEW_TOP - 20, VIEW_TOP + pin_h + 20
            py_ = VIEW_TOP + dy
            for r in pg.pinned:
                r.draw(ui, cr, CX0, py_, CW)
                py_ += r.h
            cr.restore()
            # subtle divider below sticky area when scrolled
            if pg.scroll.x > 4:
                cr.set_source_rgba(*txt, .09)
                cr.set_line_width(1)
                cr.move_to(CX0, round(VIEW_TOP + pin_h - 4) + .5)
                cr.line_to(CX0 + CW, round(VIEW_TOP + pin_h - 4) + .5)
                cr.stroke()
        scroll_top = VIEW_TOP + pin_h
        cr.save()
        cr.rectangle(CX0 - 14, scroll_top, CW + 28, max(0.0, VIEW_BOT - scroll_top))
        cr.clip()
        off = pg.scroll.x
        ui.clip_top, ui.clip_bot = scroll_top, VIEW_BOT
        ui.view_top, ui.view_bottom = scroll_top - 40, VIEW_BOT + 40
        ui.draw_page(cr, pg, CX0, scroll_top - off + dy, CW, PH)
        ui.clip_top, ui.clip_bot = -1e9, 1e9
        if not live:
            ui.zones = keep
        ui.pointer = saved
        self.max_scroll = {i: max(0.0, pg.height() - (VIEW_BOT - scroll_top))}
        cr.restore()
        # interactive scrollbar
        total = pg.height()
        view = max(40.0, VIEW_BOT - scroll_top)
        if total > view + 2 and live:
            frac = view / total
            th = max(32.0, view * frac)
            max_off = max(1.0, total - view)
            ty = scroll_top + (view - th) * (off / max_off)
            self.sbar_rect = (PW - 18, scroll_top, 18, view, th, max_off)
            sb_hot = (self.scroll_drag is not None) or (self.pointer is not None and PW - 18 <= self.pointer[0] - PAD_WIN <= PW and scroll_top <= self.pointer[1] - PAD_WIN <= VIEW_BOT)
            if sb_hot:
                ui.cursor = 'pointer'
            sw = 6.0 if sb_hot else 4.0
            rrect(cr, PW - 10 - sw / 2, ty, sw, th, sw / 2)
            cr.set_source_rgba(*txt, .34 if sb_hot else .18)
            cr.fill()
        cr.pop_group_to_source()
        cr.paint_with_alpha(alpha)

    # ----------------------------------------------------------------- input
    def _on_motion(self, ctl, x, y):
        self.pointer = (x, y)
        self._last_motion = time.monotonic()
        self.start_frames()

    def _on_leave(self, ctl):
        self.pointer = None
        self.start_frames()

    def _on_press(self, g, n, x, y):
        px, py = x - PAD_WIN, y - PAD_WIN
        was_cap = self.capture_row
        if self.entry.get_visible() and self.entry_row not in (None, 'search'):
            self.close_entry(commit=True)
        # outside the panel (inside the shadow margin): ignore
        for z in reversed(self.zones_side):
            key, zx, zy, zw, zh = z
            if zx <= px <= zx + zw and zy <= py <= zy + zh:
                if was_cap is not None:
                    self.start_capture(None)
                if key == 'close':
                    self.close()
                elif key == 'winmode':
                    self.toggle_window_mode()
                elif key == 'back':
                    self.back()
                elif key == 'fwd':
                    self.forward()
                elif key == 'search':
                    self.open_search()
                elif key == 'clear_search':
                    self.end_search()
                elif key == 'undo':
                    if self.toast_undo:
                        self.toast_undo()
                        self.toast_msg, self.toast_undo = '已撤销', None
                elif isinstance(key, tuple) and key[0] == 'cat':
                    ci = key[1]
                    self.select(self.last_sub.get(ci, self.cat_of.index(ci)))
                elif isinstance(key, tuple) and key[0] == 'tab':
                    self.select(key[1])
                else:
                    self.select(key)
                self.start_frames()
                return
        for row, kind, zx, zy, zw, zh in reversed(self.ui.zones):
            if zx <= px <= zx + zw and zy <= py <= zy + zh and self.vtop(self.shown()) <= py <= VIEW_BOT:
                if kind == 'slide':
                    if was_cap is not None:
                        self.start_capture(None)
                    break           # sliders are driven by the drag gesture
                if was_cap is not None and not (row is was_cap and kind == 'record'):
                    self.start_capture(None)
                self.ui.last_zone = (zx, zy, zw, zh)
                row.click(self.ui, kind, px - zx, py - zy)
                break
        else:
            if was_cap is not None:
                self.start_capture(None)
            if WINDOW and py < SEARCH_Y - 4:            # the bare strip at the top moves the window, like a title bar
                self.win.get_surface().begin_move(g.get_device(), 1, x, y, g.get_current_event_time())
        self.start_frames()

    def start_capture(self, row):
        if self.capture_row is not None:
            self.capture_row.recording = False
        self.capture_row = row
        if row is not None:
            self.close_entry(commit=True)
            row.recording = True
        self.start_frames()

    def open_entry(self, row, rect):
        self.start_capture(None)
        if self.entry.get_visible() and self.entry_row not in (None, 'search', row):
            self.close_entry(commit=True)
        zx, zy, zw, zh = rect
        self.entry_row = row
        self.entry.set_text(row.value)
        self.entry.set_visibility(not getattr(row, 'secret', False))
        self.entry.set_placeholder_text(row.ph)
        self.entry.set_margin_start(int(PAD_WIN + zx))
        self.entry.set_margin_top(int(PAD_WIN + zy))
        self.entry.set_size_request(int(zw), int(zh))
        self.entry.set_visible(True)
        self.entry.grab_focus()

    def close_entry(self, commit=False):
        row = self.entry_row
        if commit and self.entry.get_visible() and row not in (None, 'search') and not getattr(row, 'live_filter', False):
            self._commit_row(row, self.entry.get_text().strip())
        if self.entry.get_visible():
            self.entry.set_visible(False)
        self.entry_row = None
        if self.searching and not self.query:
            self.end_search()

    def _commit_row(self, row, text):
        if row is None:
            return
        if getattr(row, 'is_hex', False) and text:
            import theme_engine as TE
            hx = TE.normalize_hex(text)
            if not hx:
                self.toast('颜色格式不对，请输入类似 #3584e4 的 6 位色号')
                return
            text = hx
        if text != row.value:
            old = row.value
            row.value = text
            if getattr(row, 'instant', False):
                row.set_(text)
            else:
                self.apply(row.title, row.set_, text, lambda: old, lambda v, r=row: setattr(r, 'value', v))

    # --------------------------------------------------------------- search
    def shown(self):
        return -1 if (self.searching and self.search_page is not None) else self.cur

    def open_search(self, text=None):
        self.close_entry()
        self.searching = True
        self.entry_row = 'search'
        self.entry.set_text(self.query if text is None else text)
        self.entry.set_placeholder_text('搜索设置 (拼音/英文)')
        self.entry.set_visibility(True)
        self.entry.set_margin_start(int(PAD_WIN + 38))
        self.entry.set_margin_top(int(PAD_WIN + SEARCH_Y))
        self.entry.set_size_request(int(SIDE_W - 72), int(SEARCH_H))
        self.entry.set_visible(True)
        self.entry.grab_focus()
        self.entry.set_position(-1)
        self._run_search()
        self.start_frames()

    def end_search(self):
        self.searching = False
        self.query = ''
        self.search_page = None
        self.search_hits = []
        self.search_sel = 0
        if self.entry.get_visible():
            self.entry.set_visible(False)
        self.entry_row = None
        self.start_frames()

    def _start_bg_index(self):
        """Warm the search index incrementally across idle ticks so typing never freezes the UI."""
        if not self.closing and self._idx_pos < len(self.flat):
            GLib.idle_add(self._index_step)
        return False

    def _index_page(self, i):
        from ds_ui import Group as G, Section as S
        key, tab, _icon, _b = self.flat[i]
        ct = self.cats[self.cat_of[i]][1]
        title = ct if len(self.cats[self.cat_of[i]][3]) == 1 else '%s › %s' % (ct, tab)
        syn = SYNONYMS.get(key, '')
        out = []

        def pack(t, where, extra, row, show, page_syn=''):
            t_low = t.lower()
            if _pinyin is not None:
                ft, it_ = _pinyin.keys(t)
                fw, iw = _pinyin.keys(where)
                title_key = (t_low + ' ' + ft + ' ' + it_).lower()
                blob = ' '.join((title_key, extra, where, fw, iw, page_syn)).lower()
            else:
                title_key = t_low
                blob = ' '.join((t_low, extra, where, page_syn)).lower()
            out.append((t, where, blob, title_key, i, row, show))

        pack(tab, ('打开页面 · ' + title) if tab != title else '打开页面', title, None, None, syn)
        for chapter, items, show in self.page(i).chapters():
            sec, home = '', title + (' › ' + chapter if chapter else '')
            if chapter:
                pack(chapter, home, title, None, show, syn)
            for it in items:
                if isinstance(it, S):
                    sec = it.title
                if isinstance(it, FoldGroup) and it.title:
                    where_fg = home + (' › ' + sec if sec and sec not in home else '')
                    pack(it.title, where_fg, (it.sub or '') + ' ' + sec, it, show)
                for r in it.rows if isinstance(it, G) else ():
                    t = getattr(r, 'title', None)
                    if not t or not isinstance(t, str):
                        continue
                    sub = getattr(r, 'sub', None) or ''
                    where = home + (' › ' + sec if sec and sec not in home else '')
                    pack(t, where, sub + ' ' + sec, r, show)
        return out

    def _index_step(self):
        if self.closing or self._idx_pos >= len(self.flat):
            self.indexed = time.monotonic()
            return False
        try:
            self.index.extend(self._index_page(self._idx_pos))
        except Exception:
            pass
        self._idx_pos += 1
        if self._idx_pos < len(self.flat):
            return True
        self.indexed = time.monotonic()
        return False

    def _ensure_index(self):
        if self._idx_pos < len(self.flat):
            while self._idx_pos < len(self.flat):
                try:
                    self.index.extend(self._index_page(self._idx_pos))
                except Exception:
                    pass
                self._idx_pos += 1
            self.indexed = time.monotonic()
        elif time.monotonic() - self.indexed > 30:
            self.index = []
            self._idx_pos = 0
            self._ensure_index()

    def _run_search(self):
        from ds_ui import Group as G, Info as I, Page as Pg, Result as R, Section as S
        q = self.query.strip().lower()
        if not q:
            self.search_page = None
            self.search_hits = []
            self.search_sel = 0
            return
        self._ensure_index()
        terms = q.split()
        hits = [h for h in self.index if all(t in h[2] for t in terms)]
        # Rank: exact/prefix title match > title/pinyin match > page match > shorter title
        hits.sort(key=lambda h: (
            not h[0].lower().startswith(terms[0]),
            not all(t in h[3] for t in terms),
            h[5] is not None,
            len(h[0]),
        ))
        hits = hits[:40]
        self.search_hits = hits
        self.search_sel = min(self.search_sel, max(0, len(hits) - 1))
        rows = [R(t, where, (lambda i=i, r=r, s=s: self.jump(i, r, s)), selected=(idx == self.search_sel))
                for idx, (t, where, _txt, _tk, i, r, s) in enumerate(hits)]
        self.search_page = Pg('搜索', S('找到 %d 项 · ↑↓ 选择 · 回车直达' % len(hits) if hits else '没有找到「%s」' % self.query.strip()),
                              G(*rows) if rows else G(I('换个说法试试，比如「模糊」「blur」「dock」「快捷键」「深色」。', 50), card=False))

    def _update_search_sel(self, delta):
        if not self.search_hits or self.search_page is None:
            return
        self.search_sel = max(0, min(len(self.search_hits) - 1, self.search_sel + delta))
        rows = [r for it in self.search_page.items for r in getattr(it, 'rows', []) if hasattr(r, 'selected')]
        for idx, r in enumerate(rows):
            r.selected = (idx == self.search_sel)
        if rows:
            ry = 46.0 + self.search_sel * 58.0
            view = VIEW_BOT - VIEW_TOP0
            if ry < self.search_page.target + 20:
                self.search_page.target = max(0.0, ry - 40)
            elif ry + 64 > self.search_page.target + view:
                self.search_page.target = max(0.0, ry + 70 - view)
        self.start_frames()

    def _entry_changed(self, entry):
        if self.entry_row == 'search':
            self.query = entry.get_text()
            self.search_sel = 0
            self._run_search()
            self.start_frames()
        elif getattr(self.entry_row, 'live_filter', False):
            text = entry.get_text()
            self.entry_row.value = text
            self.entry_row.on_change(text)
            self.start_frames()

    def jump(self, i, row, show=None):
        self.end_search()
        if show:
            show()
        self.select(i)
        pg = self.page(i)
        if row is not None:
            y = 0.0
            found = None
            for it in pg.items:
                if isinstance(it, FoldGroup):
                    if it is row:
                        it.open = True
                        found = y
                    else:
                        ry = y + it.header_h
                        for r in it.rows:
                            if r is row:
                                it.open = True
                                it.sp['o'].snap(1.0)
                                found = ry
                            ry += r.h
                    y += it.h + 14
                elif isinstance(it, Group):
                    ry = y
                    for r in it.rows:
                        if r is row:
                            found = ry
                        ry += r.h
                    y += it.h + 14
                else:
                    y += it.h
            if found is not None:
                pg.target = max(0.0, found - 60)
                self.ui.flash = (row, time.monotonic() + 1.8)
                GLib.timeout_add(1900, lambda: self.start_frames() or False)
        self.start_frames()

    def _entry_commit(self, entry):
        if self.entry_row == 'search':      # Enter in search: open the highlighted hit
            pg = self.search_page
            rows = [r for it in (pg.items if pg else []) for r in getattr(it, 'rows', []) if hasattr(r, 'go')]
            if rows:
                rows[min(self.search_sel, len(rows) - 1)].go()
            return
        if getattr(self.entry_row, 'live_filter', False):
            self.close_entry(commit=False)
            self.start_frames()
            return
        row = self.entry_row
        text = entry.get_text().strip()
        self.close_entry(commit=False)
        self._commit_row(row, text)
        self.start_frames()

    def select(self, i, record=True, part=''):
        self.start_frames()
        self.start_capture(None)
        if self.searching:
            self.end_search()
        else:
            self.close_entry(commit=True)
        self.last_sub[self.cat_of[i]] = i
        if i in range(len(self.flat)) and self.flat[i][0] in self.pages:
            self.pages[self.flat[i][0]].sync()
        if record:
            entry = (i, part or '')
            if not self.hist or self.hist[self.hist_i] != entry:
                self.hist = self.hist[:self.hist_i + 1] + [entry]
                if len(self.hist) > 40:
                    self.hist.pop(0)
                self.hist_i = len(self.hist) - 1
        if i == self.cur:
            return
        if self.cat_of[i] != self.cat_of[self.cur]:
            self.tab_sp.snap(self._sub_index(i))
        self.prev_cur = self.cur
        self.cur = i
        self.page_t.x, self.page_t.v, self.page_t.t = 0.0, 0.0, 1.0
        self._side_reveal(self.cat_of[i])

    # ------------------------------------------------------------ header & breadcrumbs
    def _sub_index(self, i):
        ci = self.cat_of[i]
        return i - self.cat_of.index(ci)

    def vtop(self, i):
        """Top of the content area (uniform sleek header, no double-wrapping tabs)."""
        return VIEW_TOP0

    def _draw_header(self, cr):
        if self.searching and self.search_page is not None:
            return
        txt, p = self.ui.txt, self.pointer
        ci = self.cat_of[self.cur]
        ctitle = self.cats[ci][1]
        ptitle = self.flat[self.cur][1]
        multi = len(self.cats[ci][3]) > 1
        x = CX0
        # Back & Forward navigation buttons when history has entries
        if self.can_back() or self.can_forward():
            for key, ok, sign in (('back', self.can_back(), -1), ('fwd', self.can_forward(), 1)):
                bx, by = x + 13, 38.0
                hot = ok and p is not None and abs(p[0] - PAD_WIN - bx) < 14 and abs(p[1] - PAD_WIN - by) < 14
                if hot:
                    self.ui.cursor = 'pointer'
                cr.arc(bx, by, 13, 0, math.tau)
                cr.set_source_rgba(*txt, (.16 if hot else .08) if ok else .03)
                cr.fill()
                cr.set_source_rgba(*txt, (.92 if hot else .72) if ok else .22)
                cr.set_line_width(1.7)
                cr.set_line_cap(1)
                cr.set_line_join(1)
                cr.move_to(bx + 2.5 * sign, by - 4.5)
                cr.line_to(bx - 2.5 * sign, by)
                cr.line_to(bx + 2.5 * sign, by + 4.5)
                cr.stroke()
                if ok:
                    self.zones_side.append((key, bx - 14, by - 14, 28, 28))
                x += 30
            x += 8
        if multi:
            dl(cr, gfx.text_layout(ctitle, 12, False), x, 16, (*txt, .45))
            dl(cr, gfx.text_layout(ptitle, 21, True), x, 33, (*txt, 1))
        else:
            dl(cr, gfx.text_layout(ctitle, 24, True), x, 23, (*txt, 1))

    # ------------------------------------------------------------ slider & scrollbar dragging
    def _drag_begin(self, g, x, y):
        px, py = x - PAD_WIN, y - PAD_WIN
        # Scrollbar drag
        if self.sbar_rect is not None:
            sx, sy, sw, sh, th, max_off = self.sbar_rect
            if sx <= px <= sx + sw and sy <= py <= sy + sh:
                pg = self.page(self.shown())
                self.scroll_drag = (pg, sy, sh, th, max_off)
                frac = clamp((py - sy - th / 2) / max(1.0, sh - th))
                pg.target = frac * max_off
                pg.scroll.snap(pg.target)
                self.start_frames()
                return
        if not (self.vtop(self.shown()) <= py <= VIEW_BOT):
            return
        for row, kind, zx, zy, zw, zh in reversed(self.ui.zones):
            if kind == 'slide' and zx <= px <= zx + zw and zy <= py <= zy + zh:
                self.drag_row, self.drag_x0, self.drag_y0 = row, px, py
                row.drag_y = py
                row.slide_to(px)
                self.start_frames()
                return

    def _drag_update(self, g, dx, dy):
        if self.scroll_drag is not None:
            pg, sy, sh, th, max_off = self.scroll_drag
            if self.pointer is not None:
                py = self.pointer[1] - PAD_WIN
                frac = clamp((py - sy - th / 2) / max(1.0, sh - th))
                pg.target = frac * max_off
                pg.scroll.snap(pg.target)
                self.start_frames()
            return
        if self.drag_row is not None:
            self.drag_row.drag_y = self.drag_y0 + dy
            self.drag_row.slide_to(self.drag_x0 + dx)
            self.start_frames()

    def _drag_end(self, g, dx, dy):
        if self.scroll_drag is not None:
            self.scroll_drag = None
            self.start_frames()
            return
        if self.drag_row is not None:
            self.drag_row.drag_y = self.drag_y0 + dy
            self.drag_row.slide_to(self.drag_x0 + dx)
            self.drag_row.slide_commit(self.ui)
            self.drag_row = None
            self.start_frames()

    def _side_limit(self):
        return max(0.0, getattr(self, 'side_total', 0.0) - (PH - SIDE_TOP - 36))

    def _side_reveal(self, ci):
        if not self.side_ys or ci < 0 or ci >= len(self.side_ys):
            return
        top = self.side_ys[ci] - SIDE_TOP
        view = PH - SIDE_TOP - 36
        if top - 20 < self.side_target:
            self.side_target = max(0.0, top - 20)
        elif top + CAT_H + 80 > self.side_target + view:
            self.side_target = min(self._side_limit(), top + CAT_H + 80 - view)

    def _on_scroll(self, ctl, dx, dy):
        if self.pointer is not None:
            px, py = self.pointer[0] - PAD_WIN, self.pointer[1] - PAD_WIN
            if px < SIDE_W:
                lim = self._side_limit()
                if lim > 1.0:
                    self.side_target = max(0.0, min(lim, self.side_target + dy * 48))
                    self.start_frames()
                return True
            # If scrolling over an open bounded Choice dropdown, scroll it instead of the page
            for ch in self.ui.open_choices:
                bx, by, bw, bh = ch.drop_box
                if bx <= px <= bx + bw and by <= py <= by + bh and ch.handle_scroll(dy):
                    self.start_frames()
                    return True
        if self.entry_row != 'search' and not getattr(self.entry_row, 'live_filter', False):
            self.close_entry(commit=True)
        pg = self.page(self.shown())
        view_h = max(40.0, VIEW_BOT - self.vtop(self.shown()) - pg.pinned_height())
        limit = max(0.0, pg.height() - view_h)
        pg.target = max(0.0, min(limit, pg.target + dy * 72))
        self.start_frames()
        return True

    @staticmethod
    def _niri_combo(keyval, state):
        name = Gdk.keyval_name(keyval) or ''
        if not name or name in ('Shift_L', 'Shift_R', 'Control_L', 'Control_R', 'Alt_L', 'Alt_R',
                                'Super_L', 'Super_R', 'Meta_L', 'Meta_R', 'ISO_Level3_Shift', 'Caps_Lock', 'Num_Lock'):
            return None
        # Normalize shifted ASCII letters / common symbols back to XKB key names niri expects
        if len(name) == 1 and name.islower():
            name = name.upper()
        parts = []
        if state & Gdk.ModifierType.SUPER_MASK:
            parts.append('Mod')
        if state & Gdk.ModifierType.CONTROL_MASK:
            parts.append('Ctrl')
        if state & Gdk.ModifierType.ALT_MASK:
            parts.append('Alt')
        if state & Gdk.ModifierType.SHIFT_MASK:
            parts.append('Shift')
        parts.append(name)
        return '+'.join(parts)

    def _on_key(self, ctl, keyval, keycode, state):
        name = Gdk.keyval_name(keyval)
        if self.capture_row is not None:
            if name == 'Escape':
                self.start_capture(None)
                return True
            combo = self._niri_combo(keyval, state)
            if combo:
                row = self.capture_row
                self.start_capture(None)
                if getattr(row, 'self_toast', False):
                    row.set_(combo)
                else:
                    row.value = combo
                    row.set_(combo)
                    self.toast('已录制按键：%s' % combo)
                self.start_frames()
            return True
        if self.entry.get_visible():
            if name == 'Escape':
                if self.entry_row == 'search':
                    self.end_search()
                else:
                    self.close_entry(commit=False)
                return True
            if self.entry_row == 'search':
                if name == 'Down':
                    self._update_search_sel(1)
                    return True
                if name == 'Up':
                    self._update_search_sel(-1)
                    return True
            return False            # typing goes to the entry
        if state & Gdk.ModifierType.ALT_MASK and name == 'Left':
            self.back()
            return True
        if state & Gdk.ModifierType.ALT_MASK and name == 'Right':
            self.forward()
            return True
        if name == 'Page_Down':
            pg = self.page(self.shown())
            view_h = max(40.0, VIEW_BOT - self.vtop(self.shown()) - pg.pinned_height())
            pg.target = min(max(0.0, pg.height() - view_h), pg.target + view_h * .8)
            self.start_frames()
            return True
        if name == 'Page_Up':
            pg = self.page(self.shown())
            view_h = max(40.0, VIEW_BOT - self.vtop(self.shown()) - pg.pinned_height())
            pg.target = max(0.0, pg.target - view_h * .8)
            self.start_frames()
            return True
        if name == 'Escape':
            if self.searching:
                self.end_search()
            elif not WINDOW:                            # an ordinary window does not vanish at that key
                self.close()
        elif WINDOW and name in ('w', 'q') and state & Gdk.ModifierType.CONTROL_MASK:
            self.close()
        elif (name == 'slash' or (name == 'f' and state & Gdk.ModifierType.CONTROL_MASK)):
            self.open_search()
        elif not (state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK)) and Gdk.keyval_to_unicode(keyval) > 32:
            self.open_search(self.query + chr(Gdk.keyval_to_unicode(keyval)))    # just start typing to search
        elif name in ('Down', 'Tab'):
            self.select(min(len(self.flat) - 1, self.cur + 1))
        elif name == 'Up':
            self.select(max(0, self.cur - 1))
        else:
            return False
        self.start_frames()
        return True


def main():
    app = Gtk.Application(application_id='dev.pr.DeskSettings2', flags=Gio.ApplicationFlags.FLAGS_NONE)
    holder = {}

    def on_activate(a):
        if holder.get('app') is None:
            a.hold()
            holder['app'] = App(a)
        else:
            holder['app'].closing = False
            holder['app'].start_frames()
            if WINDOW:
                holder['app'].win.present()

    app.connect('activate', on_activate)
    app.run([])
    again = holder['app'].again if 'app' in holder else None
    if again:
        os.execvpe(sys.executable, [sys.executable, str(HERE / 'ds_app.py')], dict(os.environ, DS_PAGE=again))


if __name__ == '__main__':
    main()
