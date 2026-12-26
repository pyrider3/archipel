"""Where the launcher keeps things, and how often what was used."""
import json
import math
import os
import shutil
import time
from pathlib import Path

HOME = Path.home()
DIR = Path(os.environ.get('XDG_STATE_HOME') or HOME / '.local/state') / 'archipel/launcher'
FOLDERS = Path(os.environ.get('XDG_CONFIG_HOME') or HOME / '.config') / 'archipel/launcher-files.json'
INDEX, CLIPS, USAGE = DIR / 'index.db', DIR / 'clip.db', DIR / 'usage.json'


def ready():
    """Make the folder; the first time, take over what an earlier launcher has gathered (it keeps its own copy)."""
    if DIR.exists():
        return
    DIR.mkdir(parents=True, mode=0o700)
    old, conf = HOME / '.local/state/launcher-files', HOME / '.config/launcher-files/config.json'
    if (old / 'clip.db').exists():
        import sqlite3
        a, b = sqlite3.connect('file:%s?mode=ro' % (old / 'clip.db'), uri=True), sqlite3.connect(CLIPS)
        with b:
            a.backup(b)                                     # a copy that is whole even while it is being written to
        a.close()
        b.close()
        os.chmod(CLIPS, 0o600)
    if (old / 'index.db').exists():
        shutil.copy2(old / 'index.db', INDEX)
    try:                                                        # there the names of programs had no ".desktop"
        was = json.loads((old / 'usage.json').read_text())
        USAGE.write_text(json.dumps({k + '.desktop' * (k.startswith('app:') and not k.endswith('.desktop')): v for k, v in was.items()}))
    except (OSError, ValueError, AttributeError):
        pass
    if conf.exists() and not FOLDERS.exists():
        FOLDERS.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(conf, FOLDERS)


def usage():
    try:
        d = json.loads(USAGE.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def used(key):
    d = usage()
    e = d.get(key) or {'n': 0, 't': 0}
    d[key] = {'n': min(e['n'] + 1, 500), 't': time.time()}
    if len(d) > 3000:
        for k in sorted(d, key=lambda k: d[k]['t'])[:500]:
            del d[k]
    tmp = USAGE.with_suffix('.tmp')
    tmp.write_text(json.dumps(d))
    os.replace(tmp, USAGE)


def habit(e, now):
    """What earlier use adds to the score: often, and lately."""
    if not e:
        return 0.0
    return min(2.6, math.log1p(e['n']) * .7) * (.45 + .55 / (1 + max(0, now - e['t']) / 86400 / 14))
