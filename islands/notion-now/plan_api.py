"""Client for the personal planning system (MCP over plain JSON-RPC). Used by the island for add / edit / done / delete.

The token lives in ~/.config/notion-now/plan_token (mode 600). Every function raises PlanError with a short Chinese message.
"""
import datetime as dt
import json
import os
from pathlib import Path
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

URL_FILE = Path.home() / '.config/notion-now/plan_url'     # one line: your planning system's MCP endpoint


def url():
    try:
        return URL_FILE.read_text().strip()
    except OSError:
        return ''
CONFIG_DIR = Path((os.environ.get('XDG_CONFIG_HOME') or str(Path.home() / '.config'))) / 'notion-now'
TOKEN = CONFIG_DIR / 'plan_token'
FMT = '%Y-%m-%dT%H:%M'


class PlanError(Exception):
    pass


def tz():
    try:
        return ZoneInfo(json.loads((CONFIG_DIR / 'config.json').read_text()).get('timezone', 'Asia/Shanghai'))
    except (OSError, ValueError):
        return ZoneInfo('Asia/Shanghai')


def call(name, **args):
    URL = url()
    if not URL:
        raise PlanError('未设置规划系统地址')
    try:
        token = TOKEN.read_text().strip()
    except OSError:
        raise PlanError('尚未连接规划系统') from None
    body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}}).encode()
    req = urllib.request.Request(URL, body, {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
                                             'Accept': 'application/json, text/event-stream', 'User-Agent': 'notion-now/2'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            reply = json.load(r)
    except urllib.error.HTTPError as e:
        raise PlanError('令牌无效' if e.code in (401, 403) else '规划系统出错 (%d)' % e.code) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise PlanError('网络连接失败') from None
    result = reply.get('result') or {}
    text = (result.get('content') or [{}])[0].get('text', '')
    if reply.get('error') or result.get('isError'):
        raise PlanError((text or (reply.get('error') or {}).get('message') or '操作失败')[:40])
    try:
        return json.loads(text)
    except ValueError:
        return text


def iid(event_id):
    """'plan:42' -> 42"""
    try:
        return int(str(event_id).split(':', 1)[1])
    except (IndexError, ValueError):
        raise PlanError('不是规划系统里的条目') from None


def wall(ts):
    return dt.datetime.fromtimestamp(ts, tz()).strftime(FMT)


def quick_add(text):
    return call('quick_add', text=text)


def add(title, start_ts=None, end_ts=None, **extra):
    args = dict(title=title, **extra)
    args['start'] = wall(start_ts) if start_ts else None
    if end_ts:
        args['end'] = wall(end_ts)
    return call('create_item', **args)


def move(event_id, start_ts, end_ts):
    return call('update_item', id=iid(event_id), start=wall(start_ts), end=wall(end_ts))


def rename(event_id, title):
    return call('update_item', id=iid(event_id), title=title)


def set_note(event_id, note):
    return call('update_item', id=iid(event_id), note=note)


def complete(event_id, done=True):
    return call('complete_item', id=iid(event_id), done=done)


def delete(event_id):
    return call('delete_item', id=iid(event_id))


def agenda(day=None):
    return call('get_agenda', **({'date': day} if day else {}))
