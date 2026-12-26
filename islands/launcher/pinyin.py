"""Chinese names as they are typed: 音乐 is found with "yinyue" and with "yy".

pinyin.json holds the usual reading of every character (from ICU's transliteration data, Unicode licence); the readings
that depend on the word are listed here.
"""
import json
import re
from functools import lru_cache
from pathlib import Path

HAN = re.compile('[\u3400-\u9fff]')
# other readings that turn up in names of programs and files; every combination is tried
MORE = dict(乐='yue le', 行='hang xing', 重='chong zhong', 长='chang zhang', 调='diao tiao', 会='kuai hui', 藏='cang zang', 还='huan hai',
            弹='dan tan', 传='zhuan chuan', 降='xiang jiang', 角='jue jiao', 校='jiao xiao', 差='cha chai', 称='cheng chen', 省='xing sheng',
            相='xiang', 载='zai', 只='zhi', 种='zhong', 转='zhuan', 单='dan shan', 度='du', 参='can shen', 给='gei ji', 和='he',
            便='bian pian', 大='da', 都='dou du', 得='de', 地='di de', 了='le liao', 着='zhe zhuo', 曲='qu', 量='liang', 数='shu',
            处='chu', 应='ying', 卡='ka qia', 率='lv shuai', 识='shi', 模='mo mu', 似='si shi', 解='jie', 圈='quan', 盛='sheng cheng',
            薄='bao bo', 粘='nian zhan', 削='xiao xue', 勒='le lei', 爪='zhua zhao', 仔='zai zi', 钥='yao yue', 堡='bao pu', 尉='wei yu', 拓='tuo ta')


@lru_cache(1)
def table():
    data = json.loads(Path(__file__).with_name('pinyin.json').read_text())
    out = {c: (reading,) for reading, chars in data.items() for c in chars}
    out.update({c: tuple(v.split()) for c, v in MORE.items()})
    return out


def syllables(text):
    """[(what to type for it, its place in the text)] for every reading of the text, eight at most."""
    ways, t = [[]], table()
    for n, ch in enumerate(text):
        if HAN.match(ch):
            readings = t.get(ch)
            if not readings:
                continue
        elif ch.isalnum():
            readings = (ch.lower(),)
        else:
            continue
        if len(ways) * len(readings) > 8:
            readings = readings[:1]
        ways = [w + [(r, n)] for w in ways for r in readings]
    return ways


@lru_cache(20000)
def keys(text):
    """(full pinyin, initials), the readings separated by spaces; empty if there is no Chinese in it."""
    if not HAN.search(text):
        return '', ''
    ways = syllables(text[:200])
    return (' '.join(dict.fromkeys(''.join(r for r, _ in w) for w in ways)),
            ' '.join(dict.fromkeys(''.join(r[0] for r, _ in w) for w in ways)))


def places(text, typed):
    """The characters of `text` that `typed` stands for, by pinyin or initials, or ()."""
    if not HAN.search(text):
        return ()
    for w in syllables(text[:200]):
        for start in range(len(w)):
            left, hit = typed, []
            for reading, n in w[start:]:                          # whole syllables; the last may be cut short
                if left.startswith(reading):
                    left = left[len(reading):]
                elif reading.startswith(left):
                    left = ''
                else:
                    break
                hit.append(n)
                if not left:
                    return tuple(hit)
            if ''.join(r[0] for r, _ in w[start:]).startswith(typed):
                return tuple(n for _, n in w[start:start + len(typed)])
    return ()
