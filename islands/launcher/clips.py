#!/usr/bin/env python3
"""The clipboard's history: text only, readable only by its owner, never what a password manager has marked.

clips.py add      keep what is on standard input (called by wl-paste --watch, which the launcher starts)
"""
import os
import sqlite3
import subprocess
import sys
import time

import pinyin
import store

MOST, LONGEST = 1000, 20000


def base():
    new = not store.CLIPS.exists()
    con = sqlite3.connect(store.CLIPS, timeout=3)
    if new:
        os.chmod(store.CLIPS, 0o600)
    con.execute('CREATE TABLE IF NOT EXISTS clips(id INTEGER PRIMARY KEY, text TEXT UNIQUE, ts REAL, tl TEXT, pf TEXT, pi TEXT)')
    return con


def add():
    data = sys.stdin.buffer.read(LONGEST * 4 + 1)
    kinds = subprocess.run(['wl-paste', '--list-types'], capture_output=True, text=True).stdout
    text = data.decode('utf-8', 'replace').strip()
    if 'passwordManagerHint' in kinds or not text or len(text) > LONGEST:
        return
    with base() as con:
        con.execute('DELETE FROM clips WHERE text=?', (text,))
        con.execute('INSERT INTO clips(text,ts,tl,pf,pi) VALUES(?,?,?,?,?)', (text, time.time(), text[:400].lower(), *pinyin.keys(text[:200])))
        con.execute('DELETE FROM clips WHERE id NOT IN (SELECT id FROM clips ORDER BY ts DESC LIMIT ?)', (MOST,))


def query(text, most=60):
    """[(id, text, time)], the newest first."""
    if not store.CLIPS.exists():
        return []
    words, out = text.lower().split(), []
    con = base()
    for n, clip, at, low, full, first in con.execute('SELECT id,text,ts,tl,pf,pi FROM clips ORDER BY ts DESC'):
        if all(w in low or w in (full or '') or w in (first or '') for w in words):
            out.append((n, clip, at))
            if len(out) >= most:
                break
    con.close()
    return out


def forget(n=None):
    """Remove one entry, or all of them."""
    con = base()
    with con:
        con.execute('DELETE FROM clips' + ('' if n is None else ' WHERE id=?'), () if n is None else (n,))
    if n is None:
        con.execute('VACUUM')                               # else the text would still be in the file
    con.close()


if __name__ == '__main__' and sys.argv[1:] == ['add']:
    store.ready()
    add()
