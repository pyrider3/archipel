"""Emoji with English names from GTK's own table and Chinese words for the ones that are used most."""
from functools import lru_cache

import pinyin

CHINESE = '''😀笑 开心|😁露齿笑 嘻嘻|😂笑哭|🤣笑翻 打滚|😊微笑 害羞|😇天使|🙂微笑 呵呵|🙃倒脸|😉眨眼|😌放松|😍花痴 喜欢|🥰喜爱 爱|😘飞吻 亲亲|😋好吃 馋|😜吐舌 调皮
🤪疯狂|🤨怀疑 挑眉|🧐观察 单片眼镜|🤓书呆子|😎墨镜 酷|🥳庆祝 派对|😏得意 坏笑|😒不屑|😞失望|😔难过 沉思|😟担心|😕困惑|🥺可怜 求求|😢流泪 哭|😭大哭 痛哭|😤哼 生气
😠生气|😡愤怒 发火|🤬骂人|🤯爆炸 震惊|😳脸红|🥵热|🥶冷|😱惊恐 尖叫|😨害怕|😰冷汗|😥失落|😓流汗 汗|🤗抱抱 拥抱|🤔思考 想|🤭捂嘴笑|🤫嘘 安静|🤥说谎|😶沉默|😐无语 面无表情
😬尴尬|🙄翻白眼 白眼|😯惊讶|😴睡觉 困|🤤流口水|😪困倦|😵晕|🤐闭嘴|🤢恶心|🤮吐|🤧打喷嚏 感冒|😷口罩 生病|🤒发烧|🤕受伤|🤑发财 钱|🤠牛仔|😈恶魔|👿恶魔|💀骷髅 笑死|👻鬼 幽灵
👽外星人|🤖机器人|💩便便 屎|😺猫 笑|🙈捂眼 猴子 非礼勿视|🙉捂耳 猴子|🙊捂嘴 猴子|👍赞 点赞 好|👎踩 差|👌好的 OK|✌️胜利 耶|🤞祈祷 好运|🤟爱你|🤘摇滚|🤙打电话|👈左 指|👉右 指|👆上 指|👇下 指
☝️食指|✋手掌 停|👋挥手 你好 再见|👏鼓掌|🙌举手 欢呼|🤝握手 合作|🙏拜托 谢谢 祈祷|✍️写字|💪肌肉 加油 强|👀眼睛 看|🧠大脑|👶宝宝|🧑‍💻程序员 电脑|🏃跑步|💃跳舞|❤️爱心 红心 爱|🧡橙心|💛黄心|💚绿心|💙蓝心
💜紫心|🖤黑心|🤍白心|💔心碎|💕爱心|💯满分 一百|💢生气|💥爆炸|💫头晕 星|💦汗 水|💤睡觉|🔥火 热门|✨闪亮 星星|⭐星星 收藏|🌟星星|🎉庆祝 礼花|🎊彩球|🎁礼物|🎂蛋糕 生日|🎄圣诞树 圣诞|🎅圣诞老人|🧧红包|🏮灯笼
🐶狗|🐱猫|🐭老鼠|🐹仓鼠|🐰兔子|🦊狐狸|🐻熊|🐼熊猫|🐯老虎|🦁狮子|🐮牛|🐷猪|🐸青蛙|🐵猴子|🐔鸡|🐧企鹅|🐦鸟|🐴马|🦄独角兽|🐝蜜蜂|🦋蝴蝶|🐢乌龟|🐍蛇|🐉龙|🐳鲸鱼|🐬海豚|🐟鱼|🐙章鱼
🌸樱花 花|🌹玫瑰|🌻向日葵|🌲树|🌵仙人掌|🍀四叶草 幸运|🍁枫叶|🍎苹果|🍌香蕉|🍉西瓜|🍇葡萄|🍓草莓|🍑桃子|🥭芒果|🍅番茄|🥑牛油果|🌽玉米|🍞面包|🍔汉堡|🍟薯条|🍕披萨|🌭热狗|🍜面条 拉面|🍚米饭|🍣寿司|🥟饺子|🍦冰淇淋
🍩甜甜圈|🍪饼干|🍫巧克力|🍬糖|🍵茶|☕咖啡|🧋奶茶|🍺啤酒|🍻干杯|🥤饮料|⚽足球|🏀篮球|🏓乒乓球|🏸羽毛球|🎮游戏|🎲骰子|🎵音乐|🎶音乐|🎤唱歌 麦克风|🎧耳机|🎬电影|📷相机 拍照|📱手机|💻电脑|⌨️键盘|🖥️显示器 电脑|🔋电池
💡灯泡 主意|🔌插头|💰钱|💵钞票|💳银行卡|📈上涨 趋势|📉下跌|📊图表|📅日历|📌图钉|📎回形针|✂️剪刀|📝笔记 备忘|📚书|📖看书|✏️铅笔|📁文件夹|📦包裹 快递|📧邮件|🔍搜索 放大镜|🔒锁|🔓解锁|🔑钥匙|🔨锤子|🔧扳手|⚙️齿轮 设置
🚗汽车|🚕出租车|🚌公交|🚲自行车|✈️飞机|🚀火箭 起飞|🚄高铁|🚢轮船|🏠家 房子|🏢办公楼|🏫学校|🏥医院|🌍地球|🌙月亮 晚安|☀️太阳 晴|⛅多云|☁️云|🌧️下雨 雨|⛈️雷雨|❄️雪 雪花|🌈彩虹|⚡闪电|🌊海浪|⏰闹钟|⏳沙漏 等待
✅完成 对勾 正确|❌错误 叉|⚠️警告 注意|❓问号 疑问|❗感叹号|➕加|➖减|➡️右箭头|⬅️左箭头|⬆️上箭头|⬇️下箭头|🔄刷新 循环|🆕新|🆗好的|🔴红圆|🟢绿圆|🔵蓝圆|🇨🇳中国 国旗|🏳️白旗 投降|🚩红旗 旗'''


@lru_cache(1)
def table():
    """[(emoji, title, all words, pinyin, initials)], the common ones first."""
    import re

    from gi.repository import Gio, GLib
    import gi.repository.Gtk  # noqa: F401
    english, order = {}, []
    try:
        data = Gio.resources_lookup_data('/org/gtk/libgtk/emoji/en.data', Gio.ResourceLookupFlags.NONE)
        rows = GLib.Variant.new_from_bytes(GLib.VariantType('a(aussasasu)'), data, True).unpack()
    except (GLib.Error, TypeError):
        rows = []
    for codes, name, _own, words, _more, _group in rows:
        sign = ''.join(chr(c) for c in codes if c)                 # 0: where a skin tone would go
        english[sign.replace('\ufe0f', '')] = (sign, name, ' '.join([name, *words]))
        order.append(sign.replace('\ufe0f', ''))
    out, done = [], set()
    for part in CHINESE.replace('\n', '|').split('|'):
        m = re.match(r'([^\u4e00-\u9fffA-Z]+)(.+)', part)
        sign, words = m.group(1), m.group(2)
        bare = sign.replace('\ufe0f', '')
        done.add(bare)
        keys = [pinyin.keys(w) for w in words.split()]
        out.append((sign, words.split()[0], (words + ' ' + english.get(bare, ('', '', ''))[2]).lower(),
                    ' '.join(k[0] for k in keys), ' '.join(k[1] for k in keys)))
    out += [(*english[b][:2], english[b][2].lower(), '', '') for b in order if b not in done]
    return out


def query(text, most=160):
    words, rows = text.lower().split(), []
    for n, (sign, title, all_, full, first) in enumerate(table()):
        score = 0
        for w in words:
            own = all_.split()
            s = 5 if w == title or w in own else 3 if any(o.startswith(w) for o in own) or any(p.startswith(w) for p in full.split()) \
                else 2 if w in first.split() else 1 if len(w) > 2 and w in all_ else 0
            if not s:
                break
            score += s
        else:
            rows.append((-score, n, sign, title))
    rows.sort()
    return [(sign, title) for _s, _n, sign, title in rows[:most]]
