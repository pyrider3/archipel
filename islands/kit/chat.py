"""One question to a chat model, answered with JSON: over the network to a service that speaks OpenAI's format, or to the Claude Code
installed on this computer, with the account it is signed in with. Shared by the screenshot translation and the
sentence (islands/say). Only the standard library; used by small programs of their own, never by an island itself.

The key is read from its file here and goes to the service of `url` and nowhere else.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from urllib.parse import urlparse


class Failed(Exception):
    """With words for the user."""


class Straight(urllib.request.HTTPRedirectHandler):
    """Never go anywhere else than where the user said: the key would go along."""

    def redirect_request(self, *_a):
        return None


def key_of(path):
    try:
        with open(path) as f:
            key = f.read().strip()
    except OSError:
        return ''
    if not key.isascii() or any(c.isspace() for c in key):
        raise Failed('密钥不对')
    return key


def talk(url, model, key, messages, who='服务', most=8000, wait=30):
    """The JSON object the model answers with."""
    url = url.rstrip('/')
    where = urlparse(url)
    if where.scheme != 'https' and where.hostname not in ('localhost', '127.0.0.1', '::1'):
        raise Failed('接口地址要以 https:// 开头')
    if not url.endswith('/chat/completions'):
        url += '/chat/completions'
    body = dict(model=model, stream=False, max_tokens=most, response_format=dict(type='json_object'), messages=messages)
    if (where.hostname or '').endswith('deepseek.com'):
        body['thinking'] = dict(type='disabled')                         # it is on by default, and slow
    head = {'Content-Type': 'application/json', 'User-Agent': 'archipel'}
    if key:
        head['Authorization'] = 'Bearer ' + key
    try:
        with urllib.request.build_opener(Straight).open(urllib.request.Request(url, json.dumps(body).encode(), head), timeout=wait) as r:
            said = json.load(r)['choices'][0]['message']['content']
    except urllib.error.HTTPError as e:
        raise Failed({401: '密钥不对', 402: '账户余额不足', 403: '这个密钥没有权限', 404: '接口地址或模型名不对', 400: '接口不接受这个请求，请检查模型名',
                      422: '接口不接受这个请求，请检查模型名', 429: '请求太频繁，请稍等一下'}.get(e.code, '%s出错（%d）' % (who, e.code))) from None
    except (OSError, urllib.error.URLError):
        raise Failed('连不上' + who) from None
    except (ValueError, KeyError, IndexError, TypeError):
        raise Failed(who + '的回答看不懂') from None
    return object_in(said, who)


def object_in(said, who):
    """The JSON object in an answer, also when there are words or a fence round it."""
    said = said if isinstance(said, str) else ''
    for text in (re.sub(r'^\s*```(?:json)?|```\s*$', '', said), said[said.find('{'):said.rfind('}') + 1]):
        try:
            got = json.loads(text)
        except ValueError:
            continue
        if isinstance(got, dict):
            return got
    raise Failed(who + '的回答看不懂')


# -------------------------------------------------------------------- the Claude Code of this computer
CLAUDE_WAIT = 40


def claude():
    """Where it is, or None."""
    return shutil.which('claude', path='%s:%s' % (os.environ.get('PATH', '/usr/bin'), os.path.expanduser('~/.local/bin')))


def claude_env():
    """Not what another Claude Code left there, if one happens to have started us."""
    return {k: v for k, v in os.environ.items() if not k.startswith('CLAUDE') and k != 'LD_PRELOAD'}


def claude_argv(path, model, rules, stream=False):
    """It can only answer: no tools, no servers, no settings, no memory, no record. stream: many questions, as lines of JSON."""
    how = ['--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose'] if stream else ['--output-format', 'json']
    return [path, '-p', '--safe-mode', '--tools', '', '--strict-mcp-config', '--disable-slash-commands', '--no-chrome', '--no-session-persistence',
            '--setting-sources', '', '--model', model, '--system-prompt', rules, *how]


def why(text):
    """Its complaint, in words for the user."""
    text = str(text or '').lower()
    if re.search('log ?in|authenticat|oauth|401|api key', text):
        return '本机的 Claude 还没有登录：在终端运行一次 claude'
    if re.search('limit|quota|429|credit', text):
        return 'Claude 的额度暂时用完了'
    if re.search('connect|network|timed? ?out|fetch|enotfound|econn', text):
        return '连不上 Claude'
    return 'Claude 没有答上来'


def talk_claude(path, model, rules, text):
    """One question, as talk()."""
    try:
        r = subprocess.run(claude_argv(path, model, rules), input=text, capture_output=True, text=True, env=claude_env(), timeout=CLAUDE_WAIT + 20,
                           cwd=os.environ.get('XDG_RUNTIME_DIR') or tempfile.gettempdir())
        d = json.loads(r.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise Failed('本机的 Claude 没有答上来') from None
    if d.get('is_error'):
        raise Failed(why(d.get('result')))
    return object_in(d.get('result'), 'Claude')
