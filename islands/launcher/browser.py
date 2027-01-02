"""Browser omnibar capabilities for the Archipel launcher:
- Direct URL / domain / localhost / IPv4 detection & smart scheme normalization
- Site-search bangs (gh, bili, zh, bd, gg, yt, arch, aur, wiki, fy, ...)
- Lightweight, non-locking Chromium / Firefox / Zen bookmarks & history search
- Default-browser incognito / private-window launching
"""
import json
import math
import os
import re
import shlex
import shutil
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlparse

from gi.repository import Gio

import pinyin

# Real public/private TLDs so typing `baidu.com` or `archlinux.org` opens directly
# while code/doc filenames like `main.py`, `settings.json`, `readme.md` stay untouched.
TLDS = frozenset({
    'com', 'cn', 'net', 'org', 'io', 'dev', 'ai', 'app', 'co', 'me', 'cc', 'tv', 'gg',
    'xyz', 'top', 'vip', 'gov', 'edu', 'mil', 'int', 'info', 'biz', 'tech', 'cloud',
    'site', 'online', 'store', 'live', 'pro', 'sh', 'so', 'to', 'im', 'in', 'jp', 'kr',
    'uk', 'de', 'fr', 'ru', 'hk', 'tw', 'sg', 'au', 'ca', 'us', 'eu', 'nl', 'ch', 'se',
    'it', 'es', 'br', 'mx', 'pl', 'cz', 'ua', 'be', 'at', 'dk', 'no', 'fi', 'nz', 'my',
    'id', 'th', 'vn', 'ph', 'page', 'blog', 'news', 'wiki', 'run', 'fm', 'ly', 'gl',
    'link', 'pub', 'club', 'fun', 'space', 'work', 'life', 'world', 'one', 'icu', 'moe',
    'ac', 'la', 'is', 'ws', 'cx', 'bz', 'gs', 'ms', 'vc', 'ag', 'sc', 'lc', 'sx', 'pw',
    'cool', 'design', 'studio', 'media', 'tools', 'codes', 'systems', 'network', 'digital',
    'agency', 'email', 'games', 'video', 'music', 'chat', 'social', 'zone', 'today',
    'local', 'lan', 'internal', 'home', 'arpa', 'onion', 'localhost',
})

FILE_EXTS = frozenset({
    'py', 'pyc', 'js', 'mjs', 'cjs', 'ts', 'tsx', 'jsx', 'rs', 'go', 'c', 'h', 'cpp', 'hpp',
    'java', 'kt', 'rb', 'php', 'lua', 'sh', 'bash', 'zsh', 'fish', 'md', 'txt', 'rst',
    'json', 'jsonl', 'yaml', 'yml', 'toml', 'ini', 'cfg', 'conf', 'kdl', 'xml', 'csv',
    'html', 'htm', 'css', 'scss', 'less', 'svg', 'png', 'jpg', 'jpeg', 'webp', 'gif', 'ico',
    'bmp', 'avif', 'mp3', 'flac', 'wav', 'ogg', 'm4a', 'mp4', 'mkv', 'webm', 'mov', 'avi',
    'pdf', 'epub', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'zip', 'tar', 'gz', 'xz',
    'zst', '7z', 'rar', 'deb', 'rpm', 'pkg', 'db', 'sqlite', 'sqlite3', 'lock', 'sock',
    'log', 'tmp', 'bak', 'old', 'patch', 'diff', 'service', 'timer', 'slice', 'scope',
    'desktop', 'ttf', 'otf', 'woff', 'woff2', 'so', 'a', 'o', 'exe', 'dll', 'bin',
})

PRIVATE_SUFFIXES = ('.local', '.lan', '.internal', '.home', '.localhost')

_DOMAIN_RE = re.compile(
    r'^([a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+)(:\d{1,5})?([/?#].*)?$'
)
_LOCALHOST_RE = re.compile(r'^(localhost)(:\d{1,5})?([/?#].*)?$', re.I)
_IPV4_RE = re.compile(r'^(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})(:\d{1,5})?([/?#].*)?$')
_SCHEME_RE = re.compile(r'^(https?|ftp|file)://\S+$', re.I)
_BROWSER_INTERNAL_RE = re.compile(r'^(chrome|edge|brave|about|vivaldi)://?[a-zA-Z0-9._/?#=&%-]+$', re.I)

# Site-search shortcuts: "<bang> <query>"
BANGS = {
    'g': ('Google', 'https://www.google.com/search?q=%s'),
    'gg': ('Google', 'https://www.google.com/search?q=%s'),
    'bd': ('百度', 'https://www.baidu.com/s?wd=%s'),
    'bi': ('必应', 'https://www.bing.com/search?q=%s'),
    'bing': ('必应', 'https://www.bing.com/search?q=%s'),
    'gh': ('GitHub', 'https://github.com/search?q=%s'),
    'bili': ('哔哩哔哩', 'https://search.bilibili.com/all?keyword=%s'),
    'bl': ('哔哩哔哩', 'https://search.bilibili.com/all?keyword=%s'),
    'zh': ('知乎', 'https://www.zhihu.com/search?type=content&q=%s'),
    'yt': ('YouTube', 'https://www.youtube.com/results?search_query=%s'),
    'wiki': ('维基百科', 'https://zh.wikipedia.org/w/index.php?search=%s'),
    'arch': ('Arch Wiki', 'https://wiki.archlinux.org/index.php?search=%s'),
    'aur': ('AUR', 'https://aur.archlinux.org/packages?K=%s'),
    'fy': ('Google 翻译', 'https://translate.google.com/?sl=auto&tl=zh-CN&text=%s&op=translate'),
    'tr': ('Google 翻译', 'https://translate.google.com/?sl=auto&tl=zh-CN&text=%s&op=translate'),
    'npm': ('npm', 'https://www.npmjs.com/search?q=%s'),
    'pypi': ('PyPI', 'https://pypi.org/search/?q=%s'),
    'xhs': ('小红书', 'https://www.xiaohongshu.com/search_result?keyword=%s'),
    'ddg': ('DuckDuckGo', 'https://duckduckgo.com/?q=%s'),
}

# Skip noisy search-engine SERPs / OAuth redirects in history so results stay clean
_NOISY_RE = re.compile(
    r'/(?:search|s\?wd=|results\?search_query=|oauth|authorize|auth/|calendarAuth|login|signin|sso|callback|redirect)\b'
    r'|accounts\.google\.com|login\.microsoftonline\.com',
    re.I,
)


def _valid_port(port_str):
    if not port_str:
        return True
    try:
        return 1 <= int(port_str[1:]) <= 65535
    except ValueError:
        return False


def _is_private_ip(host):
    parts = host.split('.')
    if len(parts) != 4:
        return False
    try:
        a, b, c, d = (int(p) for p in parts)
    except ValueError:
        return False
    if not all(0 <= x <= 255 for x in (a, b, c, d)):
        return False
    return a in (10, 127) or (a == 192 and b == 168) or (a == 172 and 16 <= b <= 31) or (a == 100 and 64 <= b <= 127)


def parse_url(raw):
    """If `raw` looks like a URL, domain, localhost, or IPv4 address, return `(full_url, label, is_local)`."""
    s = (raw or '').strip()
    if not s or len(s) > 2048 or any(ch.isspace() for ch in s):
        return None
    if s[0] in './~':
        return None

    if _SCHEME_RE.match(s):
        try:
            u = urlparse(s)
            if not u.netloc and u.scheme.lower() != 'file':
                return None
            label = (u.netloc + (u.path if u.path != '/' else '') + (('?' + u.query) if u.query else '')) or s
            local = u.scheme.lower() == 'http' or (u.hostname or '') in ('localhost', '127.0.0.1')
            return s, label[:90], local
        except ValueError:
            return None

    if _BROWSER_INTERNAL_RE.match(s):
        return s, s[:90], True

    m = _LOCALHOST_RE.match(s)
    if m and _valid_port(m.group(2)):
        return 'http://' + s, s[:90], True

    m = _IPV4_RE.match(s)
    if m and _valid_port(m.group(2)):
        octets = m.group(1).split('.')
        if all(0 <= int(o) <= 255 for o in octets):
            return 'http://' + s, s[:90], True
        return None

    m = _DOMAIN_RE.match(s)
    if m and _valid_port(m.group(2)):
        host, port, tail = m.group(1), m.group(2) or '', m.group(3) or ''
        tld = host.rsplit('.', 1)[-1].lower()
        # Reject common filenames (e.g. main.py, settings.json) unless a port is explicitly given
        if not port and tld in FILE_EXTS:
            return None
        # Require a known TLD, or an explicit port, or a path on a plausible >=2-char alpha TLD
        if tld not in TLDS and not port and not (tail.startswith('/') and len(tld) >= 2 and tld.isalpha()):
            return None
        # Reject pure-numeric dotted strings that weren't valid IPv4 (e.g. 1.2.3 or 3.14)
        if all(part.isdigit() for part in host.split('.')):
            return None
        is_local = any(host.lower().endswith(sfx) for sfx in PRIVATE_SUFFIXES) or bool(port and host.lower() == 'localhost')
        scheme = 'http://' if is_local else 'https://'
        return scheme + s, s[:90], is_local

    return None


def parse_bang(raw):
    """If `raw` starts with a known site-search bang like `gh niri` or `bili 音乐`, return `(name, url, query)`."""
    s = (raw or '').strip()
    if ' ' not in s:
        return None
    prefix, rest = s.split(None, 1)
    query = rest.strip()
    if not query:
        return None
    entry = BANGS.get(prefix.lower())
    if not entry:
        return None
    name, template = entry
    full = template.replace('%s', quote(query)) if '%s' in template else (template + quote(query))
    return name, full, query


def _strip_field_codes(argv):
    """Strip freedesktop Exec field codes (%u, %U, %f, %F, %i, %c, %k, ...) while keeping real args."""
    out = []
    for tok in argv:
        if re.fullmatch(r'%[a-zA-Z]', tok):
            continue
        cleaned = re.sub(r'(?<!%)%[uUfFdDnNickvm]', '', tok).replace('%%', '%')
        if cleaned:
            out.append(cleaned)
    return out


def _private_flag_from_desktop(info):
    """Inspect .desktop actions (e.g. new-private-window / new-incognito-window) for an explicit private flag."""
    if not hasattr(info, 'get_filename'):
        return None
    fn = info.get_filename()
    if not fn or not os.path.isfile(fn):
        return None
    try:
        text = Path(fn).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None
    in_priv = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith('['):
            low = line.lower()
            in_priv = low.startswith('[desktop action') and any(k in low for k in ('private', 'incognito', 'inprivate'))
        elif in_priv and line.startswith('Exec='):
            for tok in shlex.split(line[5:]):
                if tok in ('--incognito', '--private-window', '-private-window', '--inprivate', '--private', '--incognito-mode', '--private-browsing'):
                    return tok
    return None


def incognito_argv(url):
    """Command list to open `url` in the actual default browser's incognito / private window (including wrappers)."""
    argv, hay_parts, desktop_flag = [], [], None
    try:
        info = Gio.AppInfo.get_default_for_uri_scheme('https')
        if info is not None:
            cmd = info.get_commandline() or ''
            if cmd:
                argv = _strip_field_codes(shlex.split(cmd))
            elif info.get_executable():
                argv = [info.get_executable()]
            hay_parts = [*argv, info.get_id() or '', info.get_name() or '']
            desktop_flag = _private_flag_from_desktop(info)
    except Exception:
        pass
    if argv:
        hay = ' '.join(hay_parts).lower()
        if desktop_flag:
            flag = desktop_flag
        elif any(k in hay for k in ('firefox', 'zen', 'librewolf', 'waterfox', 'floorp', 'tor-browser', 'mullvad')):
            flag = '--private-window'
        elif 'epiphany' in hay:
            flag = '--incognito-mode'
        elif 'falkon' in hay:
            flag = '--private-browsing'
        else:
            flag = '--incognito'
        return [*argv, flag, url]
    for cand, flag in (('google-chrome-stable', '--incognito'), ('google-chrome', '--incognito'),
                       ('chromium', '--incognito'), ('zen-browser', '--private-window'),
                       ('firefox', '--private-window')):
        path = shutil.which(cand)
        if path:
            return [path, flag, url]
    return ['xdg-open', url]


def _clean_url_label(url):
    try:
        u = urlparse(url)
        host = (u.netloc or '').removeprefix('www.')
        path = (u.path or '').rstrip('/')
        out = host + path
        return out[:80] if out else url[:80]
    except ValueError:
        return url[:80]


def _norm_key(url):
    try:
        u = urlparse(url)
        host = (u.netloc or '').lower().removeprefix('www.')
        path = (u.path or '').rstrip('/')
        q = ('?' + u.query) if u.query and len(u.query) <= 60 else ''
        return host + path + q
    except ValueError:
        return url.lower()


class _Entry:
    __slots__ = ('url', 'key', 'title', 'title_low', 'host', 'url_low', 'display', 'full', 'first', 'bookmark', 'visits', 'last_seen', 'source')

    def __init__(self, url, title, bookmark, visits, last_seen, source):
        self.url = url
        self.key = _norm_key(url)
        self.display = _clean_url_label(url)
        self.title = (title or '').strip() or self.display
        self.title_low = self.title.lower()
        try:
            self.host = (urlparse(url).netloc or '').lower().removeprefix('www.')
        except ValueError:
            self.host = ''
        self.url_low = self.display.lower()
        self.full, self.first = pinyin.keys(self.title)
        self.bookmark = bookmark
        self.visits = visits
        self.last_seen = last_seen
        self.source = source


class BrowserIndex:
    """Memory-lean, non-locking index of Chromium / Firefox / Zen bookmarks and frequent history."""

    MAX_HISTORY = 800
    REFRESH_GAP = 30.0

    def __init__(self):
        self._lock = threading.Lock()
        self._entries = []
        self._checked_at = 0.0
        self._sig = None
        self._include_history = False
        self._loading = False

    def _discover_files(self, include_history=False):
        home = Path.home()
        chromium_roots = (
            ('IRIS', home / '.config/wonderful-chromium'),
            ('Chrome', home / '.config/google-chrome'),
            ('Chromium', home / '.config/chromium'),
            ('Brave', home / '.config/BraveSoftware/Brave-Browser'),
            ('Vivaldi', home / '.config/vivaldi'),
            ('Edge', home / '.config/microsoft-edge'),
        )
        bm_files, hist_files, moz_files = [], [], []
        for label, root in chromium_roots:
            if not root.is_dir():
                continue
            for prof in ('Default', 'Profile 1', 'Profile 2', 'Profile 3'):
                d = root / prof
                if not d.is_dir():
                    continue
                bm = d / 'Bookmarks'
                if bm.is_file():
                    bm_files.append((label, bm))
                if include_history:
                    hi = d / 'History'
                    if hi.is_file():
                        hist_files.append((label, hi))
        for label, root in (('Zen', home / '.config/zen'), ('Zen', home / '.zen'), ('Firefox', home / '.mozilla/firefox')):
            if not root.is_dir():
                continue
            for p in root.glob('*/places.sqlite'):
                if p.is_file():
                    moz_files.append((label, p))
        return bm_files, hist_files, moz_files

    def _signature(self, bm_files, hist_files, moz_files, include_history=False):
        sig = [('include_history', bool(include_history))]
        for _, p in (*bm_files, *hist_files, *moz_files):
            try:
                st = p.stat()
                sig.append((str(p), st.st_mtime_ns, st.st_size))
            except OSError:
                pass
        return tuple(sig)

    def refresh_async(self, force=False, include_history=False):
        include_history = bool(include_history)
        now = time.monotonic()
        mode_changed = include_history != self._include_history
        if not force and not mode_changed and (self._loading or now - self._checked_at < self.REFRESH_GAP):
            return
        if self._loading and not mode_changed:
            return
        self._loading = True

        def work():
            try:
                bm_files, hist_files, moz_files = self._discover_files(include_history=include_history)
                sig = self._signature(bm_files, hist_files, moz_files, include_history=include_history)
                if not force and not mode_changed and sig == self._sig and self._entries:
                    self._checked_at = time.monotonic()
                    return
                merged = {}
                self._read_chromium_bookmarks(bm_files, merged)
                if include_history:
                    self._read_chromium_history(hist_files, merged)
                self._read_mozilla(moz_files, merged, include_history=include_history)
                entries = sorted(
                    merged.values(),
                    key=lambda e: (1 if e.bookmark else 0, e.visits, e.last_seen),
                    reverse=True,
                )
                with self._lock:
                    self._entries = entries
                    self._sig = sig
                    self._include_history = include_history
                    self._checked_at = time.monotonic()
            except Exception:
                pass
            finally:
                self._loading = False

        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _merge(merged, url, title, bookmark, visits, last_seen, source):
        if not url or not url.startswith(('http://', 'https://')) or len(url) > 512:
            return
        if not bookmark and _NOISY_RE.search(url):
            return
        entry = _Entry(url, title, bookmark, visits, last_seen, source)
        if not entry.host:
            return
        old = merged.get(entry.key)
        if old is None:
            merged[entry.key] = entry
        else:
            if bookmark and not old.bookmark:
                old.bookmark = True
                if title and len(title.strip()) >= 2:
                    old.title = title.strip()
                    old.title_low = old.title.lower()
                    old.full, old.first = pinyin.keys(old.title)
            old.visits = max(old.visits, visits)
            old.last_seen = max(old.last_seen, last_seen)

    def _read_chromium_bookmarks(self, bm_files, merged):
        def walk(node, label):
            if isinstance(node, dict):
                if node.get('type') == 'url':
                    self._merge(merged, node.get('url', ''), node.get('name', ''), True, 5, 0.0, label)
                for ch in node.get('children') or ():
                    walk(ch, label)

        for label, path in bm_files:
            try:
                data = json.loads(path.read_text(encoding='utf-8', errors='replace'))
                for root in (data.get('roots') or {}).values():
                    walk(root, label)
            except (OSError, ValueError):
                pass

    def _read_chromium_history(self, hist_files, merged):
        # Chrome timestamps are microseconds since 1601-01-01
        EPOCH_OFFSET = 11644473600
        recent_cutoff = int((time.time() - 30 * 86400 + EPOCH_OFFSET) * 1_000_000)
        for label, path in hist_files:
            try:
                with tempfile.TemporaryDirectory(prefix='archipel-bm-') as td:
                    dst = Path(td) / 'History'
                    shutil.copy2(path, dst)
                    con = sqlite3.connect(f'file:{dst}?mode=ro', uri=True, timeout=1.0)
                    try:
                        rows = con.execute(
                            "SELECT url, title, visit_count, last_visit_time FROM urls "
                            "WHERE hidden = 0 AND (url LIKE 'https://%' OR url LIKE 'http://%') "
                            "ORDER BY (visit_count * 2 + CASE WHEN last_visit_time > ? THEN 15 ELSE 0 END) DESC, last_visit_time DESC "
                            "LIMIT ?",
                            (recent_cutoff, self.MAX_HISTORY),
                        ).fetchall()
                    finally:
                        con.close()
                for url, title, visits, lvt in rows:
                    ts = max(0.0, (lvt / 1_000_000.0) - EPOCH_OFFSET) if lvt else 0.0
                    self._merge(merged, url, title or '', False, int(visits or 0), ts, label)
            except (OSError, sqlite3.Error):
                pass

    def _read_mozilla(self, moz_files, merged, include_history=False):
        for label, path in moz_files:
            try:
                with tempfile.TemporaryDirectory(prefix='archipel-moz-') as td:
                    dst = Path(td) / 'places.sqlite'
                    shutil.copy2(path, dst)
                    for ext in ('-wal', '-shm'):
                        src_extra = Path(str(path) + ext)
                        if src_extra.is_file():
                            try:
                                shutil.copy2(src_extra, Path(str(dst) + ext))
                            except OSError:
                                pass
                    con = sqlite3.connect(f'file:{dst}?mode=ro', uri=True, timeout=1.0)
                    try:
                        bms = con.execute(
                            "SELECT p.url, COALESCE(b.title, p.title, ''), COALESCE(p.visit_count, 0), COALESCE(p.last_visit_date, 0) "
                            "FROM moz_bookmarks b JOIN moz_places p ON b.fk = p.id "
                            "WHERE b.type = 1 AND (p.url LIKE 'https://%' OR p.url LIKE 'http://%')"
                        ).fetchall()
                        hist = con.execute(
                            "SELECT url, COALESCE(title, ''), COALESCE(visit_count, 0), COALESCE(last_visit_date, 0) "
                            "FROM moz_places WHERE hidden = 0 AND visit_count > 0 AND (url LIKE 'https://%' OR url LIKE 'http://%') "
                            "ORDER BY frecency DESC, last_visit_date DESC LIMIT ?",
                            (self.MAX_HISTORY // 2,),
                        ).fetchall() if include_history else ()
                    finally:
                        con.close()
                for url, title, visits, lvd in bms:
                    self._merge(merged, url, title, True, max(5, int(visits)), (lvd or 0) / 1_000_000.0, label)
                for url, title, visits, lvd in hist:
                    self._merge(merged, url, title, False, int(visits), (lvd or 0) / 1_000_000.0, label)
            except (OSError, sqlite3.Error):
                pass

    def query(self, text, most=5, all_mode=False, include_history=False):
        """Return `[(score, entry)]` matching `text` (or top sites when `all_mode` and empty `text`)."""
        with self._lock:
            entries = self._entries
        if not include_history:
            entries = [e for e in entries if e.bookmark]
        if not entries:
            return []
        q = (text or '').strip().lower()
        if not q:
            return [(10.0 if e.bookmark else 5.0 + min(3.0, math.log1p(e.visits)), e) for e in entries[:most]] if all_mode else []
        words = [w for w in re.split(r"[\s']+", q) if w]
        if not words:
            return []
        out = []
        for e in entries:
            total = 0.0
            ok = True
            for w in words:
                s = 0.0
                if e.host == w or e.host.startswith(w + '.'):
                    s = 10.0
                elif ('.' + w + '.') in ('.' + e.host + '.'):
                    s = 9.2
                elif e.host.startswith(w):
                    s = 8.2
                elif w in e.host:
                    s = 6.2
                if e.title_low == w:
                    s = max(s, 9.5)
                elif e.title_low.startswith(w):
                    s = max(s, 7.6)
                elif len(w) > 1 and w in e.title_low:
                    s = max(s, 5.4)
                elif len(w) > 1 and w in e.url_low:
                    s = max(s, 4.6)
                if s < 7.0:
                    for typed, k in ((e.full, 1.0), (e.first, 0.85)):
                        for t in typed.split():
                            if t == w:
                                s = max(s, 8.8 * k)
                            elif t.startswith(w):
                                s = max(s, 6.8 * k)
                            elif len(w) > 1 and w in t:
                                s = max(s, 3.0 * k)
                if s <= 0.0:
                    ok = False
                    break
                total += s
            if not ok:
                continue
            avg = total / len(words)
            bonus = (1.8 if e.bookmark else 0.0) + min(2.2, math.log1p(e.visits) * 0.42)
            out.append((avg + bonus, e))
        out.sort(key=lambda r: -r[0])
        return out[:most]
