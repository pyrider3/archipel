"""Everything the launcher can find. Nothing here draws; search() answers at once, later() with what takes longer."""
import ast
import json
import math
import operator
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import quote

from gi.repository import Gio, GLib

import browser
import clips
import desk
import emoji
import files
import kit
import pinyin
import store

ROOT = Path(__file__).resolve().parents[2]
MODES = [('>', '全部应用'), ('.', '文件'), (';', '剪贴板'), ('@', '窗口'), ('!', '书签'), ('=', '计算'), (':', '表情'), ('/', '操作'), ('?', '搜网页'), ('$', '命令')]
ENGINES = dict(google='https://www.google.com/search?q=', bing='https://www.bing.com/search?q=', baidu='https://www.baidu.com/s?wd=',
               duckduckgo='https://duckduckgo.com/?q=', bilibili='https://search.bilibili.com/all?keyword=')
ENGINE_NAMES = dict(google='Google', bing='必应', baidu='百度', duckduckgo='DuckDuckGo', bilibili='哔哩哔哩')
ACTIONS = [
    # title, icon, command, other words, needs a second press
    ('锁屏', 'system-lock-screen-symbolic', 'archipel-lock', 'lock', False),
    ('睡眠', 'weather-clear-night-symbolic', 'systemctl suspend', 'suspend sleep 待机', False),
    ('注销', 'system-log-out-symbolic', 'niri msg action quit -s', 'logout 退出登录', True),
    ('重启', 'system-reboot-symbolic', 'systemctl reboot', 'reboot restart', True),
    ('关机', 'system-shutdown-symbolic', 'systemctl poweroff', 'shutdown poweroff', True),
    ('截图并标注', 'camera-photo-symbolic', 'archipel-screenshot', 'screenshot 截屏', False),
    ('录屏：开始或结束', 'media-record-symbolic', 'archipel record', 'record 录像', False),
    ('取屏幕颜色', 'color-select-symbolic', 'archipel pick', 'color picker 取色', False),
    ('防休眠：开或关', 'preferences-desktop-screensaver-symbolic', 'archipel awake toggle', 'awake caffeine 不休眠', False),
    ('显示或隐藏顶栏', 'view-more-symbolic', 'archipel toggle', 'bar 状态栏', False),
    ('排列栏上的组件', 'view-grid-symbolic', 'archipel arrange', 'arrange 布局', False),
    ('打开程序坞', 'view-app-grid-symbolic', 'archipel dock on', 'dock', False),
    ('关闭程序坞', 'view-app-grid-symbolic', 'archipel dock off', 'dock', False),
    ('桌面设置', 'preferences-system-symbolic', 'archipel settings', 'settings preferences 设置', False),
    ('重启顶栏', 'view-refresh-symbolic', 'archipel restart', 'restart 刷新', False),
]


# what else the pages of the settings app are looked for by
ABOUT = dict(wifi='网络 无线 热点 VPN 代理 飞行模式', bt='耳机 蓝牙设备', sound='音量 扬声器 麦克风 提示音 静音', display='亮度 缩放 分辨率 刷新率 护眼 夜间 色温 屏幕 旋转',
             style='主题 强调色 液态玻璃 颜色 材质 黑色岛', theme='色盘 配色 深色 浅色 深色模式 壁纸取色 HEX 吸管 材质 黑色岛 液态玻璃 Material OLED 画框 Catppuccin Tokyo Gruvbox Nord', wallpaper='壁纸 背景 桌面背景 静态壁纸 动态壁纸 Wallpaper Engine 幻灯片 轮播 多屏', we='动态壁纸 wallpaper',
             niri='窗口 圆角 阴影 间距 描边 边框 标题栏', rules='窗口规则 浮动 平铺 列宽 隐私 录屏隐藏 透明度 app-id 点选窗口', bar='顶栏 胶囊 字体 大小 层级 边距 留白 深浅色', parts='顶栏 组件 排列',
             monitors='多屏 显示器 布局', glass='窗口 透明度 不透明 模糊 磨砂 终端', switch='切换窗口 Alt+Tab Win+Tab 翻页 工作区', columns='窗口 列宽 居中 焦点', motion='动画 物理 果冻 速度',
             dock='程序坞 弹窗 音量条 OSD 固定应用', lock='锁屏 hyprlock 模糊 欢迎语 密码', shortcuts='快捷键 键位 绑定 录制 keybinds 热键',
             presets='配置方案 预设 备份 导入 导出 回滚 重置 profile', services='后台服务 运行状态 重启组件 诊断', tools='截图 录屏 翻译 密钥 Claude 一句话 AI',
             custom='组件 自定义', launcher='搜索 启动器 搜索引擎 网址 浏览器 书签 历史 站内搜', tray='托盘图标', noti='勿扰 消息 通知 位置 静音', clock='时间 番茄钟 天气 秒 格式', media='音乐 播放器 频谱',
             notion='规划 日历 待办', hub='工作区', input='触控板 鼠标 键盘 输入法 滚动', power='电池 省电 空闲 息屏 合盖 休眠 性能', defaults='浏览器 打开方式', startup='自启动 开机启动 自启',
             datetime='时区 语言 日期 天气 城市 经纬度', more='关于 系统信息')


class Hit:
    """One thing that can be chosen."""

    def __init__(self, kind, key, title, sub='', icon='', run=None, verb='打开', alt=None, alt_verb='', use=None, marks=(), sure=False, sign='', data=None):
        self.kind, self.key, self.title, self.sub, self.icon = kind, key, title, sub, icon
        self.run, self.verb, self.alt, self.alt_verb = run, verb, alt, alt_verb
        self.use, self.marks, self.sure, self.sign, self.data = use, marks, sure, sign, data


# -------------------------------------------------------------------- starting things
def start(argv):
    """In a unit of its own, so that it neither ends with the launcher nor counts as part of it."""
    if shutil.which('systemd-run'):
        argv = ['systemd-run', '--user', '--quiet', '--collect', '--property=ExitType=cgroup', *desk.along(), '--', *argv]
    try:
        subprocess.Popen([str(a) for a in argv], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    except OSError:
        kit.report('launcher')


def shell(command):
    """Our own small commands; they need our PATH."""
    env = dict(os.environ, PATH='%s:%s' % (ROOT / 'bin', os.environ.get('PATH', '/usr/bin')))
    subprocess.Popen(['sh', '-c', command], env=env, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def copy(text):
    p = subprocess.Popen(['wl-copy'], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    p.stdin.write(text.encode())
    p.stdin.close()


def niri(ask):
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1)
            s.connect(os.environ['NIRI_SOCKET'])
            s.sendall((json.dumps(ask) + '\n').encode())
            return next(iter(json.loads(s.makefile().readline())['Ok'].values()))
    except (OSError, KeyError, ValueError, StopIteration, AttributeError, TypeError):
        return None


# -------------------------------------------------------------------- matching
def rate(word, text):
    """How well a word fits a name in small letters: 0 not at all, 10 exactly."""
    if not text:
        return 0.0
    if word == text:
        return 10.0
    at = text.find(word)
    if at == 0:
        return 7.5
    if at > 0:
        return 5.5 if not text[at - 1].isalnum() else 3.2 if len(word) > 1 else 0.0
    if len(word) >= 2:
        parts = re.findall(r'[a-z0-9]+', text)
        if len(parts) > 1 and ''.join(p[0] for p in parts).startswith(word):
            return 4.5
    if len(word) >= 4:                                             # letters left out: "chrme"
        n = 0
        for ch in text:
            n += n < len(word) and ch == word[n]
        if n == len(word) and text[:1] == word[0] and len(word) * 2.2 > len(text):
            return 1.2
    return 0.0


def fit(word, names, others, full, first):
    s = max([rate(word, n) for n in names], default=0.0)
    s = max(s, max([rate(word, o) * .55 for o in others], default=0.0))
    for typed, k in ((full, 1.0), (first, .86)):
        for t in typed.split():
            if t == word:
                s = max(s, 9 * k)
            elif t.startswith(word):
                s = max(s, 7 * k)
            elif len(word) > 1 and word in t:
                s = max(s, 3 * k)
    return s


def score(text, names, others=(), full='', first=''):
    text = text.lower()
    words = [w for w in re.split(r"[\s']+", text) if w]
    if not words:
        return 0.0
    each = [fit(w, names, others, full, first) for w in words]
    best = sum(each) / len(each) if all(each) else 0.0
    if len(words) > 1:                                             # pinyin on its way: "wang yi yun"
        best = max(best, fit(''.join(words), names, others, full, first))
    return best


def marks(title, text):
    """Which characters of the title the typed text stands for."""
    low, out = title.lower(), set()
    text = text.lower().strip()
    for w in [text] + text.split():
        at = low.find(w)
        if w and at >= 0:
            out.update(range(at, at + len(w)))
            if w == text:
                return tuple(sorted(out))
    return tuple(sorted(out)) or pinyin.places(title, re.sub(r"[\s']+", '', text))


# -------------------------------------------------------------------- the sources
class App:
    def __init__(self, info):
        self.id = info.get_id()
        self.icon = info.get_icon()
        kf = GLib.KeyFile()
        text = lambda key: ''
        try:
            kf.load_from_file(info.get_filename(), GLib.KeyFileFlags.KEEP_TRANSLATIONS)

            def text(key, lang='zh_CN'):
                try:
                    return kf.get_locale_string('Desktop Entry', key, lang).strip()
                except GLib.Error:
                    return ''
        except (GLib.Error, TypeError):
            pass
        self.name = text('Name') or info.get_name() or self.id
        plain = info.get_name() or ''
        self.names = list(dict.fromkeys(n.lower() for n in (self.name, plain, text('Name', 'C')) if n))
        self.about = text('GenericName') or text('Comment') or info.get_description() or ''
        self.others = [o.lower() for o in (text('GenericName'), text('GenericName', 'C'), text('Keywords').replace(';', ' '), text('Keywords', 'C').replace(';', ' '),
                                           os.path.basename(info.get_executable() or ''), self.id.removesuffix('.desktop')) if o]
        self.full, self.first = pinyin.keys(self.name)
        self.window = (info.get_startup_wm_class() or '').lower()
        self.actions = []
        for a in info.list_actions()[:8]:
            try:
                title = kf.get_locale_string('Desktop Action ' + a, 'Name', 'zh_CN')
            except GLib.Error:
                title = info.get_action_name(a)
            self.actions.append((a, title, pinyin.keys(title)))


class Sources:
    def __init__(self):
        self.apps, self.pages, self.use = [], self.settings_pages(), {}
        self.open_windows, self.asking = ([], {}), None
        self.browser = browser.BrowserIndex()
        self.load()
        if kit.option('launcher.show_browser', True):
            self.browser.refresh_async(include_history=kit.option('launcher.show_browser_history', False))

    def load(self):
        out, names = [], set()
        for i in Gio.AppInfo.get_all():
            if i.should_show() and i.get_id():
                try:
                    a = App(i)
                except Exception:
                    continue
                if a.name.lower() not in names:                    # the same program installed twice
                    names.add(a.name.lower())
                    out.append(a)
        self.apps = sorted(out, key=lambda a: a.full or a.name.lower())

    def icon_of(self, window):
        """The icon for the app_id of a window."""
        low = window.lower()
        for a in self.apps:
            if low in (a.window, a.id.removesuffix('.desktop').lower()):
                return a.icon
        return next((a.icon for a in self.apps if low.split('.')[-1] in a.others), window)

    @staticmethod
    def settings_pages():
        """[(key, title, its group)], read from the settings app without starting it."""
        try:
            text = (ROOT / 'settings-app/ds_pages.py').read_text()
        except OSError:
            return []
        out = []
        for group in re.findall(r"^    \('\w+', '([^']+)', '\w+', \[(.*?)\]\),?$", text[text.find('CATEGORIES = ['):], re.S | re.M):
            out += [(k, t, group[0]) for k, t in re.findall(r"\('(\w+)', '([^']+)', [\w.]+\)", group[1])]
        out += [(k, t, '顶栏') for k, t in re.findall(r"^    '(\w+)': \('parts', '\w+', '([^']+)'\)", text, re.M)]
        return out

    def begin(self):
        """The launcher opens."""
        self.use = store.usage()
        self.look_at_windows()
        if kit.option('launcher.show_browser', True):
            self.browser.refresh_async(include_history=kit.option('launcher.show_browser_history', False))

    def look_at_windows(self):
        """In a thread: niri answers between two pictures, which is too slow to ask for every letter."""
        def ask():
            spaces, wins = niri('Workspaces'), niri('Windows')
            self.open_windows = (wins or [], {w['id']: w for w in spaces or []})
        self.asking = threading.Thread(target=ask, daemon=True)
        self.asking.start()

    # ---------------------------------------------------------------- one kind each
    def app(self, a, text=''):
        argv = ['gtk-launch', a.id]
        return Hit('app', 'app:' + a.id, a.name, a.about if a.about != a.name else '', a.icon, lambda: start(argv), '启动', use='app:' + a.id,
                   marks=marks(a.name, text) if text else (), data=a)

    def find_apps(self, text, most):
        now, rows = time.time(), []
        for a in self.apps:
            s = score(text, a.names, a.others, a.full, a.first)
            if s:
                rows.append((s + store.habit(self.use.get('app:' + a.id), now) * (1 if s > 3 else .4) - len(a.name) * .01, a))
        rows.sort(key=lambda r: -r[0])
        return rows[:most]

    def app_actions(self, rows, text):
        """What a program offers besides opening it, such as a private window: for the best one, or when it is asked for."""
        out, best = [], rows[0] if rows else (0, None)
        for a in self.apps:
            for key, title, sound in a.actions:
                named = score(text, [title.lower()], (), *sound) if len(text) > 1 else 0
                near = a is best[1] and best[0] > 7 and len(text) > 2
                if named > 5 or near:
                    out.append((named + near + store.habit(self.use.get('app:' + a.id), time.time()), Hit(
                        'do', 'act:%s:%s' % (a.id, key), title, a.name, a.icon, lambda i=a.id, k=key: self.launch_action(i, k), '执行',
                        use='app:' + a.id, marks=marks(title, text))))
        return [h for _s, h in sorted(out, key=lambda r: -r[0])[:2]]

    @staticmethod
    def launch_action(name, key):
        info = Gio.DesktopAppInfo.new(name)
        if info:
            info.launch_action(key, None)

    def common(self, most):
        """The programs used most, for an empty field."""
        now = time.time()
        rows = [(store.habit(self.use.get('app:' + a.id), now), a) for a in self.apps]
        return [self.app(a) for s, a in sorted(rows, key=lambda r: -r[0])[:most] if s > 0]

    def windows(self, text):
        if self.asking:
            self.asking.join(.15)                                  # only right after opening is it still under way
        wins, spaces = self.open_windows
        rows = []
        for w in wins:
            title, app = w.get('title') or w.get('app_id') or '', w.get('app_id') or ''
            s = score(text, [title.lower(), app.lower()], (), *pinyin.keys(title)) if text else 1
            if s:
                t = w.get('focus_timestamp') or {}
                rows.append(((s if text else 0, not w.get('is_focused'), t.get('secs', 0)), w, title, app))
        rows.sort(key=lambda r: r[0], reverse=True)
        out = []
        for _s, w, title, app in rows:
            space = spaces.get(w.get('workspace_id')) or {}
            go = lambda i=w['id']: niri({'Action': {'FocusWindow': {'id': i}}})
            shut = lambda i=w['id']: niri({'Action': {'CloseWindow': {'id': i}}})
            out.append(Hit('window', 'win:%s' % w['id'], title, '%s · 工作区 %s%s' % (app, space.get('name') or space.get('idx') or '?', ' · 当前' if w.get('is_focused') else ''),
                           app, go, '切换', shut, '关掉窗口', marks=marks(title, text) if text else ()))
        return out

    def actions(self, text):
        rows = []
        for title, icon, command, words, sure in ACTIONS:
            s = score(text, [title.lower()], words.split(), *pinyin.keys(title)) if text else 1
            if s:
                rows.append((s, Hit('do', 'do:' + title, title, '再按一次回车确认' if sure else '', icon, lambda c=command: shell(c), '执行',
                                    marks=marks(title, text) if text else (), sure=sure)))
        rows.sort(key=lambda r: -r[0])
        return rows

    def settings(self, text):
        rows = []
        for key, title, group in self.pages:
            s = max([score(text, [t.lower()], (), *pinyin.keys(t)) * k for t, k in [(title, 1.0)] + [(w, .9) for w in ABOUT.get(key, '').split()]])
            if s > 3:
                run = lambda k=key: subprocess.Popen(['python3', str(ROOT / 'settings-app/ds_app.py')], env=dict(os.environ, DS_PAGE=k),
                                                     start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                rows.append((s, Hit('setting', 'set:' + key, title, '桌面设置 · ' + group, 'preferences-system-symbolic', run, '打开', marks=marks(title, text))))
        rows.sort(key=lambda r: -r[0])
        return rows

    def files(self, text, most):
        home, out = str(store.HOME), []
        for path, name, folder, isdir in files.query(text, most, self.use):
            out.append(Hit('file', 'file:' + path, name, '~' + folder[len(home):] if folder.startswith(home) else folder, files.icon(name, isdir),
                           lambda p=path: start(['xdg-open', p]), '打开', lambda p=folder: start(['xdg-open', p]), '所在文件夹',
                           use='file:' + path, marks=marks(name, text) if text else ()))
        return out

    def clips(self, text):
        out = []
        for n, clip, at in clips.query(text):
            line = ' '.join(clip.split())[:160]
            lines = clip.count('\n') + 1
            sub = '%s · %d 字%s' % (ago(at), len(clip), ' · %d 行' % lines if lines > 1 else '')
            out.append(Hit('clip', 'clip:%d' % n, line, sub, 'edit-paste-symbolic', lambda c=clip: copy(c), '复制', marks=marks(line, text) if text else (), data=n))
        return out

    @staticmethod
    def url_hit(raw):
        parsed = browser.parse_url(raw)
        if not parsed:
            return None
        full, label, is_local = parsed
        return Hit('url', 'url:' + full, label, '直接访问 ' + full,
                   'network-server-symbolic' if is_local else 'web-browser-symbolic',
                   lambda u=full: start(['xdg-open', u]), '访问',
                   lambda u=full: start(browser.incognito_argv(u)), '无痕打开',
                   use='url:' + full, data=full)

    @staticmethod
    def bang_hit(raw):
        parsed = browser.parse_bang(raw)
        if not parsed:
            return None
        name, full, query = parsed
        return Hit('url', 'bang:' + full, query, '在 %s 中搜索' % name, 'edit-find-symbolic',
                   lambda u=full: start(['xdg-open', u]), '搜索',
                   lambda u=full: start(browser.incognito_argv(u)), '无痕搜索',
                   data=full)

    def browser_sites(self, text, most=4, all_mode=False):
        include_history = bool(kit.option('launcher.show_browser_history', False))
        rows = self.browser.query(text, most=most, all_mode=all_mode, include_history=include_history)
        out = []
        for s, e in rows:
            sub = ('书签 · ' if (include_history and e.bookmark) else '') + e.display
            icon = 'starred-symbolic' if e.bookmark else 'web-browser-symbolic'
            out.append((s, Hit('site', 'site:' + e.key, e.title, sub, icon,
                               lambda u=e.url: start(['xdg-open', u]), '访问',
                               lambda u=e.url: start(browser.incognito_argv(u)), '无痕打开',
                               use='site:' + e.key, marks=marks(e.title, text) if text else (), data=e.url)))
        return out

    @staticmethod
    def web(text):
        name = kit.option('launcher.web', 'google')
        if name == 'custom':
            url = str(kit.option('launcher.custom_web_url', '') or '').strip() or ENGINES['google']
            label = '自定义搜索'
        else:
            url = ENGINES.get(name, ENGINES['google'])
            label = ENGINE_NAMES.get(name, 'Google')
        full = url.replace('%s', quote(text)) if '%s' in url else (url + quote(text))
        return Hit('web', 'web', text, '用 %s 搜索' % label, 'web-browser-symbolic',
                   lambda u=full: start(['xdg-open', u]), '搜索',
                   lambda u=full: start(browser.incognito_argv(u)), '无痕搜索',
                   data=full)

    @staticmethod
    def command(text):
        term = os.environ.get('TERMINAL') or next((t for t in ('kitty', 'foot', 'alacritty', 'ghostty') if shutil.which(t)), 'xterm')
        return Hit('command', 'command', text, '在后台运行', 'utilities-terminal-symbolic', lambda: start(['sh', '-lc', text]), '运行',
                   lambda: start([term, 'sh', '-lc', text + '; echo; echo "[回车关闭]"; read _']), '在终端里运行')

    @staticmethod
    def sum(text, value):
        return Hit('sum', 'sum', value, text.strip(), 'accessories-calculator-symbolic', lambda: copy(value), '复制结果')

    # ---------------------------------------------------------------- all together
    def search(self, raw, common=False):
        """([hits], what later() should be asked for or None), at once."""
        raw = raw.lstrip()
        mode, text = raw[:1], raw[1:].strip()
        if not raw:
            return self.common(8) if common else [], None
        if mode == '>':
            return [self.app(a, text) for _s, a in self.find_apps(text, 60)] if text else [self.app(a) for a in self.apps], None
        if mode in '.。':
            return [], [('files', text, 40)]
        if mode in ';；':
            return self.clips(text), None
        if mode == '@':
            return self.windows(text), None
        if mode in ':：':
            return [Hit('emoji', 'emoji:' + sign, title, '', '', lambda s=sign: copy(s), '复制', sign=sign) for sign, title in emoji.query(text)], None
        if mode in '/、':
            return [h for _s, h in self.actions(text)] + [h for _s, h in self.settings(text)] if text else [h for _s, h in self.actions('')], None
        if mode in '!！':
            self.browser.refresh_async(include_history=kit.option('launcher.show_browser_history', False))
            direct = self.url_hit(text) if text else None
            sites = [h for _s, h in self.browser_sites(text, most=24, all_mode=True)]
            return ([direct] if direct else []) + sites, None
        if mode in '?？':
            if not text:
                return [], None
            bang = self.bang_hit(text)
            return ([bang] if bang else []) + [self.web(text)], None
        if mode in '$￥':
            return [self.command(text)] if text else [], None
        if mode == '=':
            value = calc(text)
            return ([self.sum(text, value)] if value else []), [('sum', text, 0)] if text and not value else None
        text, out = raw.strip(), []
        show_url = kit.option('launcher.show_url', True)
        bang = self.bang_hit(text) if show_url else None
        direct = self.url_hit(text) if (show_url and not bang) else None
        if bang:
            out.append(bang)
        elif direct:
            out.append(direct)
        show_calc = kit.option('launcher.show_calc', True)
        value = calc(text) if (show_calc and not direct and looks_like_sum(text)) else None
        if value:
            out.append(self.sum(text, value))
        max_apps = max(3, min(15, int(kit.option('launcher.max_apps', 7) or 7)))
        apps = self.find_apps(text, max_apps) if not bang else []
        rows = [(s, self.app(a, text)) for s, a in apps]
        good = 3.4 if len(text) > 1 else 6
        if not bang:
            rows += [(s * .9, h) for s, h in self.actions(text)[:3] if s > good] + [(s * .82, h) for s, h in self.settings(text)[:3] if s > good]
        rows.sort(key=lambda r: -r[0])
        site_rows = []
        if kit.option('launcher.show_browser', True) and not bang and not value and len(text) >= 2:
            raw_sites = self.browser_sites(text, most=4)
            direct_key = browser._norm_key(direct.data) if direct else None
            site_rows = [(s, h) for s, h in raw_sites if not (direct_key and browser._norm_key(h.data) == direct_key)][:3]
        if rows:                                                   # the best one leads, whatever it is
            if not out and site_rows and rows[0][0] < 7.0 and site_rows[0][0] >= 8.5:
                out.append(site_rows.pop(0)[1])
            out.append(rows[0][1])
        first = rows[0][1] if rows else None
        rest = [h for _s, h in rows if h is not first]
        out += [h for h in rest if h.kind == 'app'] + self.app_actions(apps, text) + [h for h in rest if h.kind != 'app']
        if kit.option('launcher.show_windows', True) and not bang and len(text) > 1:
            out += self.windows(text)[:3]
        out += [h for _s, h in site_rows]
        ask = []
        if show_calc and not value and not direct and not bang and re.search(r'\d.*(\s(to|in)\s+\w|换|转|到|等于|是多少)', text):
            ask.append(('sum', text, 0))
        if kit.option('launcher.files', True) and not direct and not bang and len(text) > 1:
            max_files = max(1, min(12, int(kit.option('launcher.max_files', 4) or 4)))
            ask.append(('files', text, max_files))
        tail = [self.web(text)] if kit.option('launcher.show_web', True) else []
        return out + tail, ask

    def later(self, ask):
        """The slow part, in a thread."""
        out = []
        for what, text, most in ask:
            if what == 'files':
                out += self.files(text, most)
            else:
                value = units(text)
                out += [self.sum(text, value)] if value else []
        return out


# -------------------------------------------------------------------- sums
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
       ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}
WORDS = dict(pi=math.pi, e=math.e, tau=math.tau)
CALLS = {n: getattr(math, n) for n in 'sqrt sin cos tan asin acos atan log log10 log2 exp floor ceil factorial degrees radians hypot'.split()}
CALLS.update(abs=abs, round=round, min=min, max=max, ln=math.log)


def looks_like_sum(text):
    return bool(re.search(r'\d', text) and re.search(r'[+\-*/^%×÷()（）]', text) and not re.search(r'[\u4e00-\u9fff]', text)
                and not re.fullmatch(r'[\d.]+[-/.][\d./-]*', text) or re.fullmatch(r'\w+\([\d.,\s]+\)', text))


def calc(text):
    """The value of a sum as text, or None if it is none."""
    t = text.translate(str.maketrans('×÷（），＋－＊／', '*/(),+-*/')).replace('^', '**').rstrip('= ')
    t = re.sub(r'(?<=\d),(?=\d{3}\b)', '', t)
    t = re.sub(r'(\d+(?:\.\d+)?)\s*%(?!\s*[\d(])', r'(\1/100)', t)              # 20%, but 7 % 3 stays a remainder
    t = re.sub(r'(?<=[\d)])\s*(?=\()', '*', t) if not re.search(r'[a-z]\d*\(', t) else t

    def value(n):
        if isinstance(n, ast.Expression):
            return value(n.body)
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return n.value
        if isinstance(n, ast.Name) and n.id in WORDS:
            return WORDS[n.id]
        if isinstance(n, ast.UnaryOp) and type(n.op) in OPS:
            return OPS[type(n.op)](value(n.operand))
        if isinstance(n, ast.BinOp):
            a, b = value(n.left), value(n.right)
            if isinstance(n.op, ast.Pow):
                if abs(b) > 512 or abs(a) > 1e60:
                    raise ValueError
                return a ** b
            return OPS[type(n.op)](a, b)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in CALLS and not n.keywords:
            args = [value(a) for a in n.args]
            if n.func.id == 'factorial' and args[0] > 170:
                raise ValueError
            return CALLS[n.func.id](*args)
        raise ValueError
    try:
        if len(t) > 200:
            return None
        v = value(ast.parse(t, mode='eval'))
        if isinstance(v, complex) or v != v or v in (math.inf, -math.inf):
            return None
        if isinstance(v, float):
            v = round(v, 12)
            return str(int(v)) if v == int(v) and abs(v) < 1e15 else '%.12g' % v
        return str(v) if len(str(v)) < 60 else None
    except (ValueError, SyntaxError, TypeError, ZeroDivisionError, OverflowError, KeyError, MemoryError, RecursionError):
        return None


UNITS = dict(美元='usd', 人民币='cny', 日元='jpy', 欧元='eur', 英镑='gbp', 港币='hkd', 韩元='krw', 公里='km', 千米='km', 英里='mi', 公斤='kg', 千克='kg', 磅='lb', 厘米='cm',
             毫米='mm', 英寸='inch', 英尺='ft', 小时='h', 分钟='min', 平方米='m^2', 米='m', 克='g', 等于多少='to', 换成='to', 转成='to', 是多少='to', 换='to', 转='to', 到='to', 块='cny')


def units(text):
    """10 km to mi, 100 usd to cny, 3 天: qalc knows them (its rates are as old as its last update)."""
    if not shutil.which('qalc') or len(text) > 120:
        return None
    for word, unit in UNITS.items():
        text = text.replace(word, ' %s ' % unit)
    text = re.sub(r'\s(to|in)\s+-?(?=[a-zA-Z])', ' to -', text)          # "-": 6.2 mi, not 6 mi + 376 yd
    try:
        r = subprocess.run(['qalc', '-t', '-s', 'update_exchange_rates 0', text], capture_output=True, text=True, timeout=1.5, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    out = r.stdout.strip().split('\n')[-1].strip()
    same = re.sub(r'\W', '', out).lower() == re.sub(r'\W', '', text).lower()
    return out if out and not same and len(out) < 80 and re.search(r'\d', out) and 'error' not in out.lower() and 'warning' not in out.lower() else None


def ago(at):
    s = max(0, time.time() - at)
    return '刚刚' if s < 60 else '%d 分钟前' % (s // 60) if s < 3600 else '%d 小时前' % (s // 3600) if s < 86400 else '%d 天前' % (s // 86400)
