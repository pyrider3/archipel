#!/usr/bin/env python3
"""The index of file names. files.py index: build it anew (the launcher does that by itself, at the lowest priority).

Which folders: ~/.config/archipel/launcher-files.json with roots, exclude_dir_names, exclude_paths, include_hidden_dirs.
"""
import json
import os
import sqlite3
import sys
import time

import pinyin
import store

SKIP = ['.git', 'node_modules', '__pycache__', '.cache', 'target', 'venv', '.venv', 'site-packages', 'Cache', 'Code Cache', 'GPUCache', 'Trash']
KINDS = {
    'image-x-generic': 'png jpg jpeg gif webp bmp svg avif heic tif tiff', 'video-x-generic': 'mp4 mkv webm mov avi flv m4v',
    'audio-x-generic': 'mp3 flac wav ogg m4a aac opus', 'application-pdf': 'pdf', 'x-office-document': 'doc docx odt rtf pages',
    'x-office-spreadsheet': 'xls xlsx ods csv numbers', 'x-office-presentation': 'ppt pptx odp key',
    'package-x-generic': 'zip rar 7z tar gz xz bz2 zst', 'text-x-script': 'py sh js ts rs go c cpp h lua qml kdl toml json yaml yml',
}
ICONS = {e: icon for icon, exts in KINDS.items() for e in exts.split()}
DULL = {'log', 'sqlite', 'sqlite3', 'db', 'tmp', 'lock', 'pid', 'sock', 'journal', 'wal', 'shm'}


def folders():
    try:
        c = json.loads(store.FOLDERS.read_text())
    except (OSError, ValueError):
        c = {}
    full = lambda p: os.path.expanduser(str(p)).rstrip('/')
    return ([full(p) for p in c.get('roots') or ['~']], set(c.get('exclude_dir_names') or SKIP),
            {full(p) for p in c.get('exclude_paths') or ['~/.local', '~/.steam']}, set(c.get('include_hidden_dirs') or ()), int(c.get('max_files') or 600000))


def build():
    roots, names, paths, hidden, most = folders()
    tmp = store.INDEX.with_name('index-%d.tmp' % os.getpid())
    con = sqlite3.connect(tmp)
    con.execute('CREATE TABLE files (path TEXT, name TEXT, dir TEXT, nl TEXT, pf TEXT, pi TEXT, mtime INTEGER, isdir INTEGER)')
    rows, count = [], 0
    todo = [(r, 0) for r in reversed(roots)]
    while todo and count < most:
        top, depth = todo.pop()
        try:
            entries = list(os.scandir(top))
        except OSError:
            continue
        for e in entries:
            dot = e.name.startswith('.')
            try:
                folder = e.is_dir(follow_symlinks=False)
                if folder and (e.name in names or e.path in paths or dot and not (depth == 0 and e.name in hidden)):
                    continue
                if not folder and (dot and depth == 0 or e.is_symlink() and not e.is_file()):
                    continue
                changed = int(e.stat(follow_symlinks=False).st_mtime)
            except OSError:
                continue
            rows.append((e.path, e.name, top, e.name.lower(), *pinyin.keys(e.name), changed, int(folder)))
            count += 1
            if folder:
                todo.append((e.path, depth + 1))
        if len(rows) > 20000:
            con.executemany('INSERT INTO files VALUES (?,?,?,?,?,?,?,?)', rows)
            rows.clear()
    con.executemany('INSERT INTO files VALUES (?,?,?,?,?,?,?,?)', rows)
    con.execute('CREATE INDEX idx_mtime ON files(mtime DESC)')
    con.commit()
    con.close()
    os.replace(tmp, store.INDEX)
    return count


def age():
    try:
        return time.time() - store.INDEX.stat().st_mtime
    except OSError:
        return 1e9


def icon(name, folder):
    return 'folder' if folder else ICONS.get(name.rsplit('.', 1)[-1].lower() if '.' in name else '', 'text-x-generic')


def query(text, most=30, use=None):
    """[(path, name, folder it is in, is it a folder)], the best first; without a text the files changed last."""
    if not store.INDEX.exists():
        return []
    con = sqlite3.connect('file:%s?mode=ro' % store.INDEX, uri=True)
    home, words, found = str(store.HOME), text.lower().split(), []
    try:
        if not words:
            for path, name, folder in con.execute('SELECT path,name,dir FROM files WHERE isdir=0 ORDER BY mtime DESC LIMIT 1500'):
                if (name.rsplit('.', 1)[-1].lower() if '.' in name else '') in DULL or '/.' in path[len(home):] or '/logs/' in path:
                    continue
                found.append((path, name, folder, False))
                if len(found) >= most:
                    break
            return found
        test, args = [], []
        for w in words:
            like = '%' + w.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
            test.append("(nl LIKE ? ESCAPE '\\' OR pf LIKE ? ESCAPE '\\' OR pi LIKE ? ESCAPE '\\')")
            args += [like] * 3
        now, use = time.time(), use or {}
        for path, name, folder, isdir, changed, low, full, first in con.execute(
                'SELECT path,name,dir,isdir,mtime,nl,pf,pi FROM files WHERE %s ORDER BY mtime DESC LIMIT 800' % ' AND '.join(test), args):
            score = 1.5 / (1 + max(0, now - changed) / 86400 / 30) - (.5 if isdir else 0) - len(name) / 400 + store.habit(use.get('file:' + path), now)
            for w in words:
                at = low.find(w)
                score += 3 if at == 0 else 2 if at > 0 else 2.2 if full.startswith(w) or first.startswith(w) else 1.2
                if at > 0 and not low[at - 1].isalnum():
                    score += .5
            found.append((score, path, name, folder, bool(isdir)))
        found.sort(key=lambda r: -r[0])
        return [r[1:] for r in found[:most]]
    except sqlite3.Error:
        return []
    finally:
        con.close()


if __name__ == '__main__':
    store.ready()
    if sys.argv[1:] == ['index']:
        print('indexed', build())
    else:
        for r in query(' '.join(sys.argv[2:]), use=store.usage()):
            print(r[0])
