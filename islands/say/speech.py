"""What a typed line means: "把音乐关了，九点叫我" -> [Deed('music', 'pause'), Deed('remind', (when, ''))].

understand() has only rules, and nothing leaves the computer. What they do not know may go to a chat model (ai.py), whose answer
from_model() turns into the same deeds. Neither has any effect; do.py carries the deeds out.
"""
import datetime as dt
import re
from collections import namedtuple

Deed = namedtuple('Deed', 'kind value says')               # says: what will happen, in words
DIGITS = {c: i for i, c in enumerate('零一二三四五六七八九')} | {'两': 2, '〇': 0, '俩': 2}
NUM = r'(?:\d+|[零〇一二两三四五六七八九十百]+)'
ON, OFF = r'(?:打开|开启|开开|开一下|启用|连上|开了|开)', r'(?:关闭|关掉|关上|关了|停用|断开|断了|取消|退出|别|不要|关)'
DAYS = {'今天': 0, '今晚': 0, '明天': 1, '明早': 1, '明晚': 1, '后天': 2}


PLAIN = {('mute', True): '静音', ('mute', False): '取消静音', ('dnd', True): '打开勿扰', ('dnd', False): '关掉勿扰', ('music', 'Next'): '换下一首',
         ('music', 'Previous'): '回到上一首', ('music', 'pause'): '暂停音乐', ('music', 'play'): '接着放音乐', ('night', True): '打开夜间模式',
         ('night', False): '关掉夜间模式', ('wifi', True): '打开 Wi-Fi', ('wifi', False): '关掉 Wi-Fi', ('bluetooth', True): '打开蓝牙',
         ('bluetooth', False): '关掉蓝牙', ('record', None): '开始或结束录屏', ('frame', True): '换成画框', ('frame', False): '换成顶栏',
         ('panel', 'power'): '打开电源菜单，由您来点', ('panel', 'agenda'): '打开日程', ('panel', 'bell'): '打开通知', ('panel', 'status'): '打开状态岛',
         ('panel', 'clock'): '打开时钟岛', ('panel', 'media'): '打开音乐岛', ('panel', 'tray'): '打开托盘', ('run', 'archipel-lock'): '锁屏',
         ('run', 'archipel awake on'): '不自动关屏', ('run', 'archipel awake off'): '恢复自动关屏', ('run', 'archipel-screenshot'): '截图',
         ('run', 'archipel pick'): '取色', ('run', 'archipel settings'): '打开桌面设置', ('run', 'archipel settings ai'): '打开 AI 的设置'}
CAREFUL = {('wifi', False), ('bluetooth', False), ('run', 'archipel-lock'), ('record', None), ('frame', True), ('frame', False)}    # from the model: only after a second Enter


def deed(kind, v=None, now=None):
    """A Deed with its words."""
    if kind == 'volume':
        says = '音量调到 %d' % v[1] if v[0] == 'to' else '音量%s %d' % ('加' if v[1] > 0 else '减', abs(v[1]))
    elif kind == 'light':
        says = '亮度调到 %d' % v[1] if v[0] == 'to' else '屏幕%s一点' % ('亮' if v[1] > 0 else '暗')
    elif kind == 'remind':
        when, what = v
        says = '%s 叫您%s' % (clock(when, now), what if what in ('', '起床') else '：' + what)
    elif kind == 'forget':
        says = '取消“%s”的提醒' % v if v else '取消所有提醒'
    elif kind == 'open':
        says = '打开 ' + v
    elif kind == 'search':
        says = '在启动器里搜“%s”' % v
    else:
        says = PLAIN[kind, v]
    return Deed(kind, v, says)


def number(text):
    """A number in digits or Chinese, 0 to 999; None if it is not one."""
    if re.fullmatch(r'\d+', text):
        return int(text)
    if not text or re.search(r'[^零〇一二两三四五六七八九十百]', text):
        return None
    if not re.search('[十百]', text):
        return int(''.join(str(DIGITS[c]) for c in text))
    total, last = 0, None
    for c in text:
        if c in '十百':
            total += (1 if last is None else last) * (10 if c == '十' else 100)
            last = None
        else:
            last = DIGITS[c]
    return total + (last or 0)


def clock(when, now):
    days = (when.date() - now.date()).days
    return {0: '', 1: '明天 ', 2: '后天 '}.get(days, '%d月%d日 ' % (when.month, when.day)) + when.strftime('%H:%M')


def time_in(t, now):
    """(datetime, the text without the time) or (None, t)."""
    m = re.search(r'(?:过|再过|等)?(?:(%s)个?(半)?小时(半)?)?(?:零|又)?(?:(%s|半)个?(分钟|刻钟|秒钟?|分))?(?:之后|以后|后|过后)' % (NUM, NUM), t)
    if not (m and (m[1] or m[4])):
        m = re.search(r'(?:过|再过|等|倒计时|定时|计时)(?:(%s)个?(半)?小时(半)?)?(?:零|又)?(?:(%s|半)个?(分钟|刻钟|秒钟?|分))?' % (NUM, NUM), t)
    half = re.search(r'(?<![个零〇一二两三四五六七八九十百\d])(?:过|再过|等)?半个?(?:小时|钟头)(?:之后|以后|后|过后)', t)
    if half:
        return now + dt.timedelta(minutes=30), t[:half.start()] + t[half.end():]
    if m and (m[1] or m[4]):
        secs = (number(m[1]) or 0) * 3600 + (1800 if m[2] or m[3] else 0) if m[1] else 0
        if m[4]:
            n = .5 if m[4] == '半' else number(m[4]) or 0
            secs += n * {'分': 60, '刻': 900, '秒': 1}[m[5][0]]
        if secs > 0:
            return now + dt.timedelta(seconds=secs), t[:m.start()] + t[m.end():]
    m = re.search(r'(今天|明天|后天|今晚|明早|明晚)?的?(凌晨|早上|早晨|清晨|上午|中午|下午|傍晚|晚上|夜里|半夜)?(?:(%s)(?:点钟?|时|[:：])(?:(半)|([一三])刻|(%s)分?)?|(\d{1,2})[:：](\d{2}))' % (NUM, NUM), t)
    if not m:
        return None, t
    hour = number(m[3] or m[7])
    minute = 30 if m[4] else {'一': 15, '三': 45}[m[5]] if m[5] else number(m[6]) if m[6] else int(m[8]) if m[8] else 0
    if hour is None or minute is None or hour > 24 or minute > 59:
        return None, t
    part = m[2] or ('晚上' if m[1] in ('今晚', '明晚') else '早上' if m[1] == '明早' else '')
    if part in ('下午', '傍晚', '晚上') and 1 <= hour < 12 or part == '中午' and hour < 3:
        hour += 12
    if part in ('半夜', '夜里', '晚上') and hour in (12, 24):
        hour = 24
    day = now.date() + dt.timedelta(days=DAYS.get(m[1], 0))
    when = dt.datetime.combine(day, dt.time()) + dt.timedelta(hours=hour, minutes=minute)
    if when <= now and not m[1]:
        if not part and hour < 12 and when + dt.timedelta(hours=12) > now:
            when += dt.timedelta(hours=12)                      # "九点" in the afternoon is nine in the evening
        while when <= now:
            when += dt.timedelta(days=1)
    if when <= now:
        return None, t
    return when, t[:m.start()] + t[m.end():]


def level(t, name):
    """How loud or bright: ('to', 30), ('by', 10), or None."""
    t = re.sub('一点儿?|一些|一下', '些', t).replace('一半', '半')
    m = re.search(r'(?:百分之)?(%s)\s*%%?' % NUM, t)
    n = number(m[1]) if m else None
    if n is not None and re.search(r'(大|高|亮|加|增)[了]?\s*(?:百分之)?%s' % NUM, t):
        return 'by', min(n, 100)
    if n is not None and re.search(r'(小|低|暗|减|降)[了]?\s*(?:百分之)?%s' % NUM, t) and not re.search('到|为|成', t):
        return 'by', -min(n, 100)
    if n is not None:
        return 'to', min(n, 100)
    if re.search('半', t):
        return 'to', 50
    if re.search('最大|最高|最亮|拉满|开满', t):
        return 'to', 100
    if re.search('最小|最低|最暗', t):
        return 'to', 1 if name == 'light' else 0
    much = 25 if re.search('很多|多些|不少', t) else 10
    if re.search('大|高|亮|响|加|增', t):
        return 'by', much
    if re.search('小|低|暗|轻|减|降|吵|刺眼', t):
        return 'by', -much
    return None


def one(t, now):
    """The deed of one clause, or None."""
    off, on = re.search(OFF, t), re.search(ON, t)
    # taking one back before making one: "取消九点的提醒" makes no new one
    if re.search('提醒|闹钟|叫我', t) and re.search('取消|删掉?|去掉|不用|别再?(?=叫|提醒)|不要再?(?=叫|提醒)|关掉?|清空', t) and not re.search('(?:提醒|叫)我.{0,4}(?:关|取消|删)', t):
        when, rest = time_in(t, now)
        what = re.sub('取消|删掉|删|去掉|不用|别再?|不要再?|关掉|关|清空|所有|全部|叫我|提醒我?|闹钟|[的了那个吧]', '', rest).strip()
        return deed('forget', what or (when.strftime('%H:%M') if when else ''))
    # waking and reminding first: "九点提醒我关音乐" is no order to stop the music now
    if re.search('叫我|喊我|叫醒|提醒|闹钟|倒计时|定时|计时|记得', t):
        when, rest = time_in(t, now)
        if when is None:
            return Deed('unsure', t, '几点？比如“九点叫我”“十分钟后提醒我喝水”')
        what = re.sub(r'^(请|帮我|给我|麻烦|到时候|到|在|的时候|时候|定个?|设个?|一个|个)+', '', rest)
        what = re.sub(r'(叫我一声|叫我起床|叫醒我|叫我|喊我|提醒我一下|提醒我|提醒|的?闹钟|倒计时|定时|计时|记得)', '', what)
        what = re.sub(r'^(请|帮我|给我|定个?|设个?|一个|个|要|去|在|的|到)+|[的吧啊哦呢。！!]+$', '', what).strip()
        return deed('remind', (when, what or ('起床' if '起床' in t else '')), now)
    if re.search('密钥|(接入|设置|配置|用上).{0,3}(ai|人工智能)', t, re.I):
        return deed('run', 'archipel settings ai')
    if re.search('静音|闭嘴|别出声|安静', t):
        return deed('mute', not re.search('取消静音|解除静音|别静音|不要静音|关闭静音|关掉静音|关静音', t))
    if re.search('勿扰|打扰|免打扰', t):
        return deed('dnd', not re.search('(关闭|关掉|关了|取消|退出|解除|关).{0,2}(勿扰|免打扰)|(勿扰|免打扰).{0,3}(关|取消)', t))
    if re.search('下一首|下一曲|切歌|换一?首|换歌|跳过', t):
        return deed('music', 'Next')
    if re.search('上一首|上一曲|前一首', t):
        return deed('music', 'Previous')
    if re.search('音量|声音|太吵|太响|大声|小声', t):
        if re.search('声音', t) and re.search('关', t) and not re.search(NUM, t):
            return deed('mute', True)
        how = ('by', 10) if '大声' in t and not re.search('太大声', t) else ('by', -10) if re.search('太大声|小声|太吵|太响', t) else level(t, 'sound')
        return deed('volume', how) if how else Deed('unsure', t, '调到多少？比如“音量三十”')
    if re.search('夜间|护眼|暖色|蓝光', t):
        return deed('night', not off)
    if re.search('亮度|屏幕|太亮|太暗|刺眼|亮一点|暗一点', t):
        if re.search('录', t):
            return deed('record')
        how = ('by', -15) if re.search('太亮|刺眼', t) else ('by', 15) if '太暗' in t else level(t, 'light')
        return deed('light', how) if how else Deed('unsure', t, '调到多少？比如“屏幕四十”')
    if re.search('音乐|歌|播放|暂停|别放|继续放|接着放|停下', t) and not re.search('(打开|启动).{1,}', t.replace('打开音乐', '')):
        if off or re.search('暂停|停|别放', t):
            return deed('music', 'pause')
        if on or re.search('播放|放|继续|接着|来点|听', t):
            return deed('music', 'play')
    if re.search(r'wi-?fi|无线网?|网络|断网|联网|上网', t, re.I):
        no = bool(off or '断网' in t)
        return deed('wifi', not no) if no or on or '联网' in t else deed('panel', 'status')
    if '蓝牙' in t:
        return deed('bluetooth', not off) if off or on else deed('panel', 'status')
    if re.search('锁屏|锁上|锁定', t):
        return deed('run', 'archipel-lock')
    if re.search('关机|重启|注销|睡眠|休眠|待机|电源', t):
        return deed('panel', 'power')
    if re.search('防休眠|别黑屏|不要黑屏|别熄屏|保持亮屏', t):
        return deed('run', 'archipel awake on')
    if re.search('录屏|录制', t):
        return deed('record')
    if re.search('截图|截屏', t):
        return deed('run', 'archipel-screenshot')
    if re.search('取色', t):
        return deed('run', 'archipel pick')
    if re.search('顶栏|画框', t):
        return deed('frame', not ('顶栏' in t if on or not off else '画框' in t))
    if re.search('日程|安排|日历', t):
        return deed('panel', 'agenda')
    if re.search('通知|消息', t) and re.search('看|打开|有', t):
        return deed('panel', 'bell')
    if re.search('^(打开|去|看看?|进)?(桌面)?设置$', t):
        return deed('run', 'archipel settings')
    m = re.match(r'(?:搜索?一?下?|查一?下?|找一?下?)\s*(.+)', t)
    if m:
        return deed('search', m[1])
    m = re.match(r'(?:打开|启动|运行|开一下|切到|切换到|回到|去|开)\s*(.+)', t)
    return deed('open', m[1]) if m else None


# -------------------------------------------------------------------- what the model answers
def from_model(rows, now=None):
    """[Deed] from the model's list. It can only choose from what is here, within these limits; anything else is left out."""
    now = now or dt.datetime.now()
    out = []
    whole = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    for r in rows[:8] if isinstance(rows, list) else ():
        if not isinstance(r, dict):
            continue
        k, on, text = r.get('do'), r.get('on'), r.get('text')
        text = ' '.join(text.split())[:60] if isinstance(text, str) else ''
        d = None
        if k in ('volume', 'light'):
            if whole(r.get('to')):
                d = deed(k, ('to', round(max(1 if k == 'light' else 0, min(100, r['to'])))))
            elif whole(r.get('by')) and round(r['by']):
                d = deed(k, ('by', round(max(-100, min(100, r['by'])))))
        elif k in ('mute', 'dnd', 'night', 'wifi', 'bluetooth') and isinstance(on, bool):
            d = deed(k, on)
        elif k == 'awake' and isinstance(on, bool):
            d = deed('run', 'archipel awake ' + ('on' if on else 'off'))
        elif k == 'music' and r.get('how') in ('play', 'pause', 'next', 'previous'):
            d = deed('music', {'next': 'Next', 'previous': 'Previous'}.get(r['how'], r['how']))
        elif k == 'remind':
            try:
                when = dt.datetime.strptime(str(r.get('at')), '%Y-%m-%d %H:%M')
            except ValueError:
                continue
            if now < when < now + dt.timedelta(days=370):
                d = deed('remind', (when, text), now)
        elif k == 'forget':
            d = deed('forget', text)
        elif k in ('open', 'search') and text:
            d = deed(k, text)
        elif k == 'show' and ('panel', r.get('what')) in PLAIN:
            d = deed('panel', r['what'])
        elif k == 'layout' and r.get('what') in ('bar', 'frame'):
            d = deed('frame', r['what'] == 'frame')
        elif k == 'record':
            d = deed('record')
        elif k in ('lock', 'screenshot', 'pick', 'settings'):
            d = deed('run', dict(lock='archipel-lock', screenshot='archipel-screenshot', pick='archipel pick', settings='archipel settings')[k])
        if d is not None and d not in out:
            out.append(d)
    return out


def clauses(line):
    """The parts of a line that are one order each, without the politeness."""
    for t in re.split(r'[，,。；;！!\n]+|然后|接着(?=打开|关)|并且|顺便|再(?=打开|关|把|放|调)', line):
        t = re.sub(r'^(请你?|麻烦|帮我|给我|把|将|和|并|也|再)+', '', t.strip()).strip()
        t = re.sub(r'(吧|啊|哦|呀|一下|谢谢|好吗|行吗)+$', '', t).strip()
        if t:
            yield t


def loose(line, now=None):
    """Is there a long clause of which the rules may have caught one word only? A model reads that better, if there is one."""
    now = now or dt.datetime.now()
    found = ((t, one(t, now)) for t in clauses(line) if len(t) > 12)
    return any(d is not None and d.kind not in ('remind', 'forget', 'open', 'search') for _t, d in found)


def understand(line, now=None):
    """[Deed]; what is not understood is a Deed of the kind 'unknown'."""
    now = now or dt.datetime.now()
    return [one(t, now) or Deed('unknown', t, '没听懂“%s”' % t) for t in clauses(line)]
