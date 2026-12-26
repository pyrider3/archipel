#!/usr/bin/env python3
"""Ask a chat model what a line means that the rules of speech.py do not know. JSON on stdin, JSON on stdout; a program of its own, so
that it can be stopped at once.

in:  {"line": "...", "now": "2026-12-25 14:40", "day": "五", "state": {...}, "past": [[line, what was answered], ...], "url", "model", "key": PATH}
out: {"do": [...], "say": "..."} as the model gave it (speech.from_model() decides what of it is allowed), or {"error": "..."}

What is sent: the line, the lines before it, the time, and the few numbers in `state`. No notifications, no plans, no files.
"""
import json
import os
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'kit'))
from chat import Failed, key_of, talk  # noqa: E402

RULES = '''你住在一台 Linux 电脑的桌面里。用户打一句话，你把它变成桌面能做的事，或者用一两句话回答。
只输出一个 JSON 对象：{"do": [...], "say": "..."}

"do" 是要做的事，按顺序，可以为空。每一项只能是下面这些，字段照写：
{"do":"volume","to":0到100} 或 {"do":"volume","by":-100到100}   音量
{"do":"light","to":1到100} 或 {"do":"light","by":-100到100}   屏幕亮度
{"do":"mute","on":true或false}   静音
{"do":"music","how":"play"或"pause"或"next"或"previous"}
{"do":"remind","at":"YYYY-MM-DD HH:MM","text":"提醒什么，几个字，可以为空"}   到时候叫用户
{"do":"forget","text":"要取消的提醒里的字，或者 HH:MM；取消全部就写空"}
{"do":"open","text":"程序名"}   打开程序，或切到它的窗口
{"do":"search","text":"关键字"}   在启动器里搜程序、文件和设置
{"do":"dnd","on":true或false}   勿扰
{"do":"night","on":true或false}   夜间模式，屏幕变暖
{"do":"awake","on":true或false}   不自动关屏
{"do":"wifi","on":true或false}，{"do":"bluetooth","on":true或false}
{"do":"show","what":"agenda"或"bell"或"status"或"clock"或"media"或"tray"或"power"}   打开日程、通知、网络与声音、时钟与天气、音乐、托盘、电源菜单
{"do":"lock"}，{"do":"screenshot"}，{"do":"record"}，{"do":"pick"}（取色），{"do":"settings"}
{"do":"layout","what":"bar"或"frame"}   桌面用顶栏还是画框

规则：
- 时间按给你的“现在”推算，必须是将来。没说上午下午时，取最近的将来。
- 关机、重启、注销、睡眠不能直接做，用 {"do":"show","what":"power"}，由用户自己点。
- 亮度和音量看着现在的数字调：已经很低就只再低一点，或者不动。
- 用户没要求的事不要做。话里只有心情或情景时，做一两件明显合适的小事。
- 上面没有的事做不到：不要编造，在 "say" 里直说，能给替代办法就给一句。
- 日程、通知、文件的内容你看不到；问起时打开对应的地方。
- "say" 只在回答问题、说明做不到、或要问清楚时写，中文口语，称呼用“您”，最多 90 个字；其他时候写空字符串。不要在 "say" 里说已经做了什么，桌面会自己说。

例子：
用户：有点晚了，想安静会儿 → {"do":[{"do":"music","how":"pause"},{"do":"dnd","on":true}],"say":""}
用户：眼睛有点累 → {"do":[{"do":"light","by":-15},{"do":"night","on":true}],"say":""}
用户：明天要早起赶飞机，六点二十得醒 → {"do":[{"do":"remind","at":"（明天的日期） 06:20","text":"起床赶飞机"}],"say":""}
用户：一英里是多少公里 → {"do":[],"say":"大约 1.6 公里。"}
用户：帮我把昨天的照片发给小王 → {"do":[],"say":"发文件我做不到。您可以说“打开微信”，自己发给他。"}'''


def message(d):
    """One line with what belongs to it."""
    return '现在：%s，星期%s。桌面：%s\n用户：%s' % (d['now'], d['day'], json.dumps(d['state'], ensure_ascii=False), d['line'][:500])


def main():
    d = json.load(sys.stdin)
    try:
        talks = [dict(role='system', content=RULES)]
        for line, back in d.get('past', [])[-4:]:
            talks += [dict(role='user', content=line), dict(role='assistant', content=back)]
        talks.append(dict(role='user', content=message(d)))
        got = talk(d['url'], d['model'], key_of(d['key']), talks, 'AI', 700, 25)
        print(json.dumps(dict(do=got.get('do'), say=got.get('say') if isinstance(got.get('say'), str) else ''), ensure_ascii=False))
    except Failed as e:
        print(json.dumps(dict(error=str(e)), ensure_ascii=False))


if __name__ == '__main__':
    main()
