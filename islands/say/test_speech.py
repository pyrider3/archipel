"""python3 test_speech.py"""
import datetime as dt
from speech import from_model, loose, understand
NOW = dt.datetime(2026, 12, 25, 14, 40)
at = lambda d, h, m=0: dt.datetime(2026, 12, d, h, m)
WANT = [('把音乐关了，九点叫我', [('music', 'pause'), ('remind', (at(25, 21), ''))]), ('明早九点叫我起床', [('remind', (at(26, 9), '起床'))]),
 ('十分钟后提醒我喝水', [('remind', (at(25, 14, 50), '喝水'))]), ('半小时后叫我', [('remind', (at(25, 15, 10), ''))]), ('一个半小时后提醒我收衣服', [('remind', (at(25, 16, 10), '收衣服'))]),
 ('下午三点半提醒我开会', [('remind', (at(25, 15, 30), '开会'))]), ('明天下午3:20提醒我去取快递', [('remind', (at(26, 15, 20), '取快递'))]), ('提醒我8点一刻关音乐', [('remind', (at(25, 20, 15), '关音乐'))]),
 ('定个明天七点的闹钟', [('remind', (at(26, 7), ''))]), ('倒计时五分钟', [('remind', (at(25, 14, 45), ''))]), ('23点叫我', [('remind', (at(25, 23), ''))]), ('早上八点叫我', [('remind', (at(26, 8), ''))]), ('叫我起床', [('unsure', None)]),
 ('音量三十', [('volume', ('to', 30))]), ('音量调到66%', [('volume', ('to', 66))]), ('声音大一点', [('volume', ('by', 10))]), ('声音小一点', [('volume', ('by', -10))]), ('太吵了', [('volume', ('by', -10))]), ('音量加20', [('volume', ('by', 20))]), ('音量一半', [('volume', ('to', 50))]),
 ('静音', [('mute', True)]), ('取消静音', [('mute', False)]), ('屏幕四十，声音二十五', [('light', ('to', 40)), ('volume', ('to', 25))]), ('屏幕暗一点', [('light', ('by', -10))]), ('太亮了', [('light', ('by', -15))]), ('亮度最高', [('light', ('to', 100))]),
 ('放音乐', [('music', 'play')]), ('暂停', [('music', 'pause')]), ('下一首', [('music', 'Next')]), ('别放了', [('music', 'pause')]), ('继续放歌', [('music', 'play')]), ('关掉wifi', [('wifi', False)]), ('打开 Wi-Fi 然后打开蓝牙', [('wifi', True), ('bluetooth', True)]), ('关蓝牙', [('bluetooth', False)]),
 ('打开勿扰', [('dnd', True)]), ('关闭勿扰', [('dnd', False)]), ('别打扰我', [('dnd', True)]), ('打开微信', [('open', '微信')]), ('帮我打开终端吧', [('open', '终端')]), ('锁屏', [('run', 'archipel-lock')]), ('关机', [('panel', 'power')]), ('重启', [('panel', 'power')]), ('截图', [('run', 'archipel-screenshot')]),
 ('换成顶栏', [('frame', False)]), ('打开画框', [('frame', True)]), ('关掉画框', [('frame', False)]), ('打开夜间模式', [('night', True)]), ('关闭护眼', [('night', False)]), ('今天有什么安排', [('panel', 'agenda')]), ('搜一下 发票', [('search', '发票')]), ('打开设置', [('run', 'archipel settings')]), ('打开网易云音乐', [('open', '网易云音乐')]),
 ('取消九点的提醒', [('forget', '21:00')]), ('不用叫我了', [('forget', '')]), ('取消喝水的提醒', [('forget', '喝水')]), ('九点提醒我取消订阅', [('remind', (at(25, 21), '取消订阅'))]), ('删掉所有闹钟', [('forget', '')]), ('填密钥', [('run', 'archipel settings ai')]), ('设置 AI', [('run', 'archipel settings ai')]),
 ('你好', [('unknown', '你好')]), ('', []), ('二十五点叫我', [('unsure', None)]), ('打开 Google Chrome', [('open', 'Google Chrome')]), ('录屏', [('record', None)])]
MODEL = [([{'do': 'volume', 'to': 250}, {'do': 'light', 'by': -20}], [('volume', ('to', 100)), ('light', ('by', -20))]), ([{'do': 'remind', 'at': '2026-12-26 07:30', 'text': '吃药'}], [('remind', (at(26, 7, 30), '吃药'))]),
 ([{'do': 'remind', 'at': '2020-01-01 07:30', 'text': '过去'}, {'do': 'remind', 'at': 'morgen'}], []), ([{'do': 'run', 'text': 'rm -rf ~'}, {'do': 'shell', 'cmd': 'x'}, 'x', None, {'do': 'panel', 'what': 'power'}], []),
 ([{'do': 'show', 'what': 'power'}, {'do': 'show', 'what': '../x'}], [('panel', 'power')]), ([{'do': 'music', 'how': 'next'}, {'do': 'music', 'how': 'rm'}], [('music', 'Next')]), ([{'do': 'lock'}, {'do': 'awake', 'on': True}], [('run', 'archipel-lock'), ('run', 'archipel awake on')]),
 ([{'do': 'open', 'text': '微信\n; reboot'}], [('open', '微信 ; reboot')]), ([{'do': 'wifi', 'on': 'no'}, {'do': 'mute', 'on': False}], [('mute', False)]), ('nonsense', []), ({'do': 'mute'}, []), ([{'do': 'forget'}], [('forget', '')])]
LOOSE = [('把无线和蓝牙这些会分心的都掐掉', True), ('音量调到百分之三十五', False), ('帮我把屏幕的亮度调到百分之四十', False), ('明天下午三点二十提醒我去医院拿检查报告', False), ('我想找一首适合下雨天听的歌', True), ('把音乐关了，九点叫我喝水', False),
         ('屏幕太亮了我头有点疼想躺一会儿', True), ('打开 Visual Studio Code 编辑器', False)]
bad = 0
for line, want in LOOSE:
    if loose(line, NOW) != want:
        bad += 1
        print('loose:', line, not want)
for line, want in WANT:
    got = [(d.kind, d.value if d.kind != 'unsure' else None) for d in understand(line, NOW)]
    if got != want:
        bad += 1
        print('%s\n   got  %s\n   want %s' % (line, got, want))
for rows, want in MODEL:
    got = [(d.kind, d.value) for d in from_model(rows, NOW)]
    if got != want:
        bad += 1
        print('%s\n   got  %s\n   want %s' % (rows, got, want))
print('%d of %d right' % (len(WANT) + len(MODEL) + len(LOOSE) - bad, len(WANT) + len(MODEL) + len(LOOSE)))
raise SystemExit(bool(bad))
