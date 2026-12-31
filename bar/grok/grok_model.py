"""What the Grok Bots are doing, their chats, and sending them messages. No drawing here.

A port of the Noctalia plugin's service.luau, model.luau, chat.luau and read_state.luau (model after hmarquez-solutions/
omarchy-grok-bot, MIT, see LICENSE). Up to Grok Bot 1.14 it reads the app's own files in ~/.config/Grok Bot. Later ones encrypt
them: then bridge.mjs asks the running app and leaves the list and the open chat in RUN. Messages also go through the bridge.
"""
import base64
import json
import os
import random
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import unquote

HOME = Path.home()
STATE = Path((os.environ.get('XDG_STATE_HOME') or str(HOME / '.local/state')))
APP = HOME / '.config/Grok Bot'
FILES = APP / 'sand-client-persistence'
DATA = STATE / 'archipel/grok'                       # pins and receipts
BRIDGE = STATE / 'noctalia-grok-bridge'              # an old name; a bridge that is running keeps using it
RUN = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/%d' % os.getuid())) / 'grok-bot-strip'

REASONS = dict(permission_request='请求你的许可', approval_required='需要你批准', local_tool_permission='请求运行本地工具',
               secret_request='需要你提供凭据', widget_options='有问题等你回答', cursor_agent='正在等待 Cursor 代理',
               email_draft='邮件草稿等待审核', slack_draft='消息草稿等待审核')
DONE = ('已停止', '已经停', '已取消', '已完成', '已经完成', '跑完了', '工作已终止', '任务已结束')
BUSY = ('有结果马上', '有结果就', '查完发你', '查完告诉你', '完成后通知', '完成后告诉', '正在处理中', '正在查询', '正在查',
        '已经开始查', '正在运行', '正在执行', "I'll report back", 'will report back')
RANK = dict(waiting=1, working=2, unread=3, idle=4)
LABELS = dict(asleep='未运行', idle='待命', working='工作中', unread='有新回复', waiting='等你处理')


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def table(v):
    return v if isinstance(v, dict) else {}


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(value, f, ensure_ascii=False)
    os.replace(tmp, path)


def key_of(name):
    """The app names its files with the base32 of a URL-encoded key."""
    stem = name.removesuffix('.blob')
    if stem == name or not re.fullmatch('[a-z2-7]+', stem):
        return ''
    stem = stem[:len(stem) - (len(stem) % 8 in (1, 3, 6))]              # lengths no encoder makes
    try:
        return unquote(base64.b32decode(stem.upper() + '=' * (-len(stem) % 8)).decode('utf-8', 'replace'))
    except ValueError:
        return ''


def clean(value, limit):
    if not isinstance(value, str):
        return ''
    s = re.sub('[\x00-\x1f\x7f]', ' ', value)
    return s[:limit] + '…' if len(s) > limit else s


def preview(value):
    if not isinstance(value, str):
        return ''
    s = next((line for line in re.split('[\r\n]+', value) if line), '')
    s = re.sub(r'^\s*[-*>#]+\s*', '', s)
    return clean(re.sub('[*`_]', '', s), 160)


def default_avatar(agent_id):
    """The look the app gives a bot that never chose one."""
    M = 0xffffffff
    h = 2166136261
    for b in agent_id.encode():
        h = (h ^ b) * 16777619 & M
    s = (h ^ h >> 16) * 73244475 & M
    s = (s ^ s >> 13) * 3266489909 & M
    s ^= s >> 16
    t = (h + 1831565813) & M
    e = (t ^ t >> 15) * (t | 1) & M
    e ^= (e + ((e ^ e >> 7) * (e | 61) & M)) & M
    r = (e ^ e >> 14) / 4294967296
    shapes = ('blob', 'pebble', 'squircle', 'tablet', 'wedge', 'hex', 'cloud', 'teardrop')
    colors = ('brown', 'red', 'orange', 'yellow', 'green', 'cyan', 'blue', 'violet', 'magenta', 'gray')
    return shapes[s % len(shapes)], colors[int(r * len(colors))]


def number(v, default=0):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def parse_roster(raw):
    rows = table(table(raw).get('value')).get('rows')
    if not isinstance(rows, list):
        return None
    out = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id'] or row.get('isHiddenFromSidebar') \
                or row.get('isRemovedFromSidebar'):
            continue
        waiting = row.get('awaitingUserResponse')
        waiting = waiting if isinstance(waiting, dict) else None
        reason = ''
        if waiting is not None:
            reason = clean(waiting.get('reasonCopy'), 180) or clean(waiting.get('reason'), 180)
            reason = REASONS.get(reason, reason) or '等待你的回答或批准'
        shape, color = default_avatar(row['id'])
        out.append(dict(id=clean(row['id'], 80), name=clean(row.get('name'), 48),
                        avatarShape=clean(row.get('avatarShape'), 24) or shape, avatarColor=clean(row.get('avatarColor'), 24) or color,
                        unread=max(0, int(number(row.get('unreadCount')))), hasUnread=row.get('hasUnread') is True,
                        waiting=waiting is not None, reason=reason, lastText=preview(table(row.get('lastEntry')).get('text')),
                        lastActivityAt=number(row.get('lastActivityAt')),
                        notify=row.get('notifyOnUpdatesEnabled') is not False and row.get('notificationsEnabled') is not False))
        if len(out) >= 96:
            break
    return out


def token(a):
    """What a read receipt remembers. It includes the count, so that a new reply with the same words is unread again."""
    return [a['lastActivityAt'], a['lastText'], a['unread'], a['hasUnread']]


def same_token(receipt, a):
    if isinstance(receipt, str):                      # the plugin stored them as JSON text
        try:
            receipt = json.loads(receipt)
        except ValueError:
            return False
    return receipt == token(a)


def pending_task(a, now):
    text = a['lastText']
    if len(text.encode()) > 600 or now - a['lastActivityAt'] > 1800000 or any(p in text for p in DONE):
        return False
    return any(p in text for p in BUSY)


def summary(s):
    if not s['running']:
        return 'Grok Bot 未运行'
    c = s['counts']
    for k, text in (('waiting', '%d 个代理等你处理'), ('working', '%d 个代理正在工作'), ('unread', '%d 个代理有未读回复')):
        if c[k]:
            return text % c[k]
    return '一切就绪，随时待命' if c['total'] else '还没有代理'


class Bots:
    """Call update() once a second; `snapshot` is what it found."""

    def __init__(self, options=lambda: {}, notify=None):
        self.options, self.notify = options, notify
        self.keys = {}                                # file name -> decoded key
        self.stamps, self.activity = {}, {}
        self.rows, self.roster, self.roster_stamp, self.good = [], None, None, 0
        self.transcripts, self.chats = {}, {}
        self._chat_file_meta = (None, None)
        self.before, self.asked = None, (None, 0)
        self.receipts = dict(table(read_json(DATA / 'read-receipts.json')))
        self.snapshot = dict(agents=[], counts=dict(waiting=0, working=0, unread=0, idle=0, total=0, messages=0), mood='asleep',
                             running=False, error='', updated=0, bridgeConnected=False, installed=True, schema=4)

    # --- reading
    def scan(self, now):
        newest = None
        try:
            entries = list(os.scandir(FILES))
        except OSError:
            entries = []
        for e in entries:
            key = self.keys.get(e.name)
            if key is None:
                key = self.keys[e.name] = key_of(e.name)
            roster = key.endswith('.roster.last-roster')
            chat = None if roster else re.search(r'\.transcript\.replicas\.([0-9a-fA-F-]+)$', key)
            if not roster and not chat:
                continue
            try:
                st = e.stat()
            except OSError:
                continue
            stamp = (st.st_mtime_ns, st.st_size)
            if roster:
                if newest is None or stamp > newest[0]:
                    newest = (stamp, Path(e.path))
            else:
                self.transcripts[chat[1]] = Path(e.path)
                if e.name in self.stamps and self.stamps[e.name] != stamp:
                    self.activity[chat[1]] = now
                self.stamps[e.name] = stamp
        return newest

    def update(self):
        now, error = time.time() * 1000, ''
        newest = self.scan(now)
        bridge = table(read_json(RUN / 'bridge-status.json'))
        if not bridge or now - number(bridge.get('updated')) >= 12000:
            disk_bridge = table(read_json(BRIDGE / 'status.json'))
            if number(disk_bridge.get('updated')) > number(bridge.get('updated')):
                bridge = disk_bridge
        connected = bridge.get('ok') is True and bridge.get('complete') is True and now - number(bridge.get('updated')) < 12000
        if connected:
            try:
                st = (RUN / 'roster.json').stat()
                newest = ((st.st_mtime_ns, st.st_size), RUN / 'roster.json')
            except OSError:                                    # a bridge from before 1.15: only names and what is busy
                if newest is None and bridge.get('agents'):
                    newest = ((number(bridge.get('updated')), 0), BRIDGE / 'status.json')
        if newest is None and self.roster_stamp and self.roster_stamp[1].parent == RUN:
            pass                                               # the app is only away for a moment
        elif newest is None:
            self.rows, self.roster_stamp = [], None            # never keep the bots of an account that is gone
        elif newest != self.roster_stamp:
            if newest[1].parent == BRIDGE:
                rows = parse_roster(dict(value=dict(rows=[dict(a, awaitingUserResponse={} if a.get('waiting') else None)
                                                          for a in bridge['agents'] if isinstance(a, dict)])))
            else:
                rows = parse_roster(read_json(newest[1])) if newest[0][1] <= 2 << 20 else None
            if rows is None:                                   # often just caught while it was being written
                error = '暂时无法读取代理状态'
                if now - self.good > 15000:
                    self.rows = []
            else:
                self.rows, self.roster_stamp, self.good = rows, newest, now
        marker = table(read_json(APP / 'desktop-status.json') or read_json(APP / 'sand-session-marker.json'))
        try:
            pid = int(marker.get('pid') or 0)
        except (TypeError, ValueError):
            pid = 0
        if pid > 0:
            try:
                running = 'grok-bot' in Path('/proc/%d/comm' % pid).read_text()
            except OSError:
                running = False
        else:
            running = number(marker.get('aliveAtMs')) > now - 150000
        live = {a.get('id'): a for a in bridge.get('agents') or [] if isinstance(a, dict)} if connected else {}
        window = max(3, min(120, number(self.options().get('working_window'), 12))) * 1000
        agents = []
        counts = dict(waiting=0, working=0, unread=0, idle=0, total=0, messages=0)
        for row in self.rows:
            a = dict(row, runtimeKnown=row['id'] in live, runtimeRunning=table(live.get(row['id'])).get('isRunning') is True)
            if same_token(self.receipts.get(a['id']), a):
                a.update(unread=0, hasUnread=False)
            unread = a['hasUnread'] or a['unread'] > 0
            if a['waiting']:
                a['state'] = 'waiting'
            elif a['runtimeRunning'] or not a['runtimeKnown'] and (self.activity.get(a['id'], 0) > now - window or pending_task(a, now)):
                a['state'] = 'working'
            else:
                a['state'] = 'unread' if unread else 'idle'
            counts[a['state']] += 1
            counts['total'] += 1
            counts['messages'] += a['unread']
            agents.append(a)
        agents.sort(key=lambda a: (RANK[a['state']], -a['lastActivityAt'], a['id']))
        mood = 'asleep' if not running else next((m for m in ('waiting', 'working', 'unread') if counts[m]), 'idle')
        self.snapshot = dict(agents=agents, counts=counts, mood=mood, running=running, version=clean(marker.get('appVersion'), 24),
                             error=error, updated=int(now), bridgeConnected=connected, schema=4,
                             installed=shutil.which('grok-bot') is not None)
        self.announce()
        return self.snapshot

    def announce(self):
        now = {a['id']: (a['state'], a['reason']) for a in self.snapshot['agents']}
        if self.before is not None and self.snapshot['running'] and self.notify and self.options().get('notify_waiting') is not False:
            for a in self.snapshot['agents']:
                if a['notify'] and a['waiting'] and self.before.get(a['id']) != now[a['id']]:
                    self.notify('Grok Bot · %s 等你处理' % a['name'], a['reason'])
        self.before = now

    # --- what has been read
    def mark(self, agents):
        """Remember these as read. Give rows as they are shown now."""
        changed = False
        for a in agents:
            raw = next((r for r in self.rows if r['id'] == a['id']), None)
            if raw and (a['unread'] > 0 or a['hasUnread']) and not same_token(self.receipts.get(a['id']), raw):
                self.receipts[a['id']] = json.dumps(token(raw), ensure_ascii=False)
                changed = True
        if changed:
            write_json(DATA / 'read-receipts.json', self.receipts)
        return changed

    def mark_chat(self, a, messages):
        """An open chat counts as read once it shows the newest message."""
        if messages and a['lastText'] and preview(messages[-1]['text']) == a['lastText']:
            return self.mark([a])
        return False

    # --- chats
    def watch(self, agent_id, force=False):
        """Tell the bridge, every few seconds, which chat is open. It writes chat.json as long as it is told."""
        who, when = self.asked
        if not force and who == agent_id and time.monotonic() - when < 4:
            return
        self.asked = (agent_id, time.monotonic())

        def ask():
            try:
                with socket.socket(socket.AF_UNIX) as s:
                    s.settimeout(5)
                    s.connect(str(BRIDGE / 'bridge.sock'))
                    s.sendall((json.dumps(dict(method='watch', agentId=agent_id)) + '\n').encode())
                    s.shutdown(socket.SHUT_WR)
                    s.recv(4096)
            except OSError:
                pass
        threading.Thread(target=ask, daemon=True).start()

    def unwatch(self):
        """Tell the bridge the chat panel closed so it immediately returns to slow idle polling."""
        if not self.asked[0]:
            return
        self.asked = (None, 0)

        def ask():
            try:
                with socket.socket(socket.AF_UNIX) as s:
                    s.settimeout(3)
                    s.connect(str(BRIDGE / 'bridge.sock'))
                    s.sendall((json.dumps(dict(method='unwatch')) + '\n').encode())
                    s.shutdown(socket.SHUT_WR)
                    s.recv(1024)
            except OSError:
                pass
        threading.Thread(target=ask, daemon=True).start()

    def messages(self, agent_id):
        """(messages, error); each message is dict(id, mine, text)."""
        path = self.transcripts.get(agent_id)
        using_run = bool(self.roster_stamp and self.roster_stamp[1].parent == RUN)
        if using_run:
            self.watch(agent_id)
            path = RUN / 'chat.json'
        if path is None:
            return [], '聊天内容要等 Grok Bot 重启后才能显示' if self.rows and not self.transcripts else '暂无本地聊天记录'
        try:
            st = path.stat()
        except OSError:
            if using_run:
                return [], '正在读取聊天记录…' if self.snapshot['bridgeConnected'] else '桥接未连接，暂时读不到聊天'
            return [], '本地记录暂不可读'
        if st.st_size > 4 << 20:
            return [], '本地记录过大'
        stamp = (st.st_mtime_ns, st.st_size)
        old = self.chats.get(agent_id)
        if old and old[0] == stamp and (not using_run or self._chat_file_meta == (stamp, agent_id)):
            return old[1], ''
        data = read_json(path)
        if data is None:                                       # being written: what we had is still right
            return (old[1], '') if old else ([], '本地记录暂不可读')
        if using_run:
            file_agent = table(data).get('agentId')
            self._chat_file_meta = (stamp, file_agent)
            if file_agent != agent_id:
                return [], '正在读取聊天记录…' if self.snapshot['bridgeConnected'] else '桥接未连接，暂时读不到聊天'
            if table(data).get('error') and not table(table(data).get('value')).get('entries'):
                return [], '聊天记录读取失败，请稍候重试'
        out = []
        entries = table(table(data).get('value')).get('entries')
        for e in entries if isinstance(entries, list) else []:
            e = table(e)
            m = table(e.get('message'))
            if e.get('kind') == 'message' and e.get('role') == 'user' and e.get('channel') is None:
                text, mine = e.get('content'), True
            elif e.get('kind') == 'send-message' and m.get('type') == 'text' and m.get('channel') is None:
                text, mine = m.get('content'), False
            else:
                continue
            if isinstance(text, str) and text:
                text = re.sub('[\x00-\x08\x0b-\x1f\x7f]', ' ', text)
                out.append(dict(id=str(e.get('id')), mine=mine, text=text[:12000] + '…' if len(text) > 12000 else text))
        out = out[-60:]
        self.chats[agent_id] = (stamp, out)
        return out, ''


def send(agent_id, text):
    """Hand a message to the app. Blocks; returns dict(ok, error). Never repeat it by itself: when the answer is lost
    the message may still have gone out."""
    if not text.strip():
        return dict(ok=False, error='请输入消息')
    if len(text) > 12000:
        return dict(ok=False, error='消息过长，请分段发送')
    request = dict(method='send', agentId=agent_id, text=text,
                   requestId='chat-%d-%d' % (time.time() * 1000, random.randint(100000, 999999)))
    sent = False
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(25)
            s.connect(str(BRIDGE / 'bridge.sock'))
            s.sendall((json.dumps(request) + '\n').encode())
            sent = True
            s.shutdown(socket.SHUT_WR)
            answer = b''
            while chunk := s.recv(65536):
                answer += chunk
        reply = json.loads(answer)
        return reply if isinstance(reply, dict) else dict(ok=False, error='发送状态未确认')
    except (OSError, ValueError):
        return dict(ok=False, error='发送状态未确认，请先看聊天记录再决定是否重发' if sent else '桥接未启动，草稿已保留')


def quiet(argv):
    try:
        subprocess.Popen([str(a) for a in argv], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError:
        pass


def bridge(action):
    """'ensure' starts the app with its bridge unless it runs; 'serve' also brings up its window."""
    import shutil
    argv = ['node', Path(__file__).resolve().parent / 'bridge.mjs', action]
    if shutil.which('systemd-run'):
        argv = ['systemd-run', '--user', '--quiet', '--collect', '--slice=app.slice', '--property=ExitType=cgroup', '--', *argv]
    quiet(argv)


def open_app():
    """Focus the app's window; start it only if there is none."""
    try:
        windows = json.loads(subprocess.run(['niri', 'msg', '--json', 'windows'], capture_output=True, timeout=3).stdout)
        for w in windows:
            if (w.get('app_id') or '').lower() in ('grok-bot', 'grok bot', 'sand'):
                quiet(['niri', 'msg', 'action', 'focus-window', '--id', w['id']])
                return
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    bridge('serve')


def pins():
    return {k: True for k, v in table(read_json(DATA / 'bar-pins.json')).items() if v}


def toggle_pin(agent_id):
    p = pins()
    if not p.pop(agent_id, None):
        p[agent_id] = True
    write_json(DATA / 'bar-pins.json', p)
