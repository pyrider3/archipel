#!/usr/bin/env python3
"""Desk watchdog: keeps the bar's helpers alive without anyone clicking 重启.

Every 5 s it runs the same health check as the settings' 运行状态 page. A component that stays broken for two checks
in a row (a helper process that the bar did not bring back) is
restarted, and a notification says what was recovered. Restarts are rate-limited so a component that keeps failing
cannot loop: at most once per 2 minutes and 3 times per hour each; after that it is left alone and reported once.

The notification daemon is also restarted when it has grown past NOTIFD_MAX_MB and has been quiet for a while
(it slowly gains memory over days of uptime).

Log: ~/.local/state/archipel-watchdog/log.txt   Status for the settings page: ~/.local/state/archipel-watchdog/status.json
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backend as B  # noqa: E402

STATE = Path.home() / '.local/state/archipel-watchdog'
LOG = STATE / 'log.txt'
STATUS = STATE / 'status.json'
CHECK_EVERY = 5.0
MIN_GAP = 120.0
MAX_PER_HOUR = 3
NOTIFD_MAX_MB = 400
HOST_MAX_MB = 600
NOTIFD_QUIET = 600.0          # only recycle notifd after this long without a new notification


def log(msg):
    STATE.mkdir(parents=True, exist_ok=True)
    line = time.strftime('%Y-%m-%d %H:%M:%S ') + msg
    try:
        with open(LOG, 'a') as f:
            f.write(line + '\n')
        if LOG.stat().st_size > 200_000:          # keep the log small
            LOG.write_text(''.join(LOG.read_text().splitlines(True)[-500:]))
    except OSError:
        pass


def notify(title, body):
    try:
        subprocess.Popen(['notify-send', '-a', '桌面守护', '-u', 'low', '-i', 'emblem-ok-symbolic', title, body],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def bar_running():
    return bool(B._proc_pids('archipel/bar/bar.py', B._procs()))         # not: it was switched off, or systemd is at it


def notifd_rss_mb():
    procs = B._procs()
    for pat, limit in (('notifd/notifd.py', NOTIFD_MAX_MB), ('islands/host.py', HOST_MAX_MB)):
        pids = B._proc_pids(pat, procs)
        if pids:
            try:
                pages = int(open('/proc/%d/statm' % pids[0]).read().split()[1])
                return pages * os.sysconf('SC_PAGE_SIZE') / 1048576, limit
            except OSError:
                return 0.0, limit
    return 0.0, NOTIFD_MAX_MB


def notifd_quiet_for():
    try:
        return time.time() - (Path.home() / '.local/state/notifd/history.json').stat().st_mtime
    except OSError:
        return NOTIFD_QUIET + 1


def main():
    STATE.mkdir(parents=True, exist_ok=True)
    lock = open(STATE / 'lock', 'w')
    import fcntl
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    log('watchdog started')
    bad_streak = {}
    history = {}                 # component id -> [restart times]
    gave_up = set()
    names = {c['id']: c['name'] for c in B.COMPONENTS}
    time.sleep(20)               # let the session settle after login
    while True:
        now = time.time()
        recovered = []
        try:
            if bar_running():
                health = B.health()
                for cid, (state, detail) in health.items():
                    if state != 'off':
                        bad_streak[cid] = 0
                        if state == 'ok':
                            gave_up.discard(cid)
                        continue
                    bad_streak[cid] = bad_streak.get(cid, 0) + 1
                    if bad_streak[cid] < 2:
                        continue                         # widgets restart their own helpers: give them a moment
                    times = [t for t in history.get(cid, []) if now - t < 3600]
                    history[cid] = times
                    if len(times) >= MAX_PER_HOUR:
                        if cid not in gave_up:
                            gave_up.add(cid)
                            log('%s keeps failing (%s); not restarting again this hour' % (cid, detail))
                            notify('%s 反复出问题' % names[cid], '一小时内已自动重启 %d 次，先不再重启。可以在 桌面设置 › 运行状态 里手动重启。' % MAX_PER_HOUR)
                        continue
                    if times and now - times[-1] < MIN_GAP:
                        continue
                    log('restarting %s: %s' % (cid, detail))
                    B.restart_component(cid)
                    history[cid].append(time.time())
                    bad_streak[cid] = 0
                    recovered.append((cid, detail))
                # notifd (or unified Cairo host) slowly grows over days: recycle it while nothing is happening
                mb, limit = notifd_rss_mb()
                if mb > limit and notifd_quiet_for() > NOTIFD_QUIET:
                    log('recycling notifd at %.0f MB (limit %d MB)' % (mb, limit))
                    B.restart_component('notifd')
        except Exception as e:                       # never die: a broken check just waits for the next round
            log('check failed: %r' % (e,))
        for cid, detail in recovered:
            notify('已自动恢复：%s' % names[cid], detail.replace('，重启即可恢复', ''))
        try:
            tmp = STATUS.with_suffix('.tmp')
            tmp.write_text(json.dumps({'t': time.time(), 'restarts': {k: v for k, v in history.items() if v},
                                       'gave_up': sorted(gave_up)}))
            os.replace(tmp, STATUS)
        except OSError:
            pass
        time.sleep(CHECK_EVERY)


if __name__ == '__main__':
    main()
