"""Bar components. Every file here that defines `COMPONENT = SomeClass` is a component named after the file."""
import importlib

DRAWN = ('clock', 'agenda', 'media', 'ruler', 'tray', 'bell', 'status', 'battery')        # those that words.py has an own look for
STUCK = (*DRAWN, 'record', 'grok')                        # and stickers.py, fused.py


def create(name, bar):
    custom = bar.settings.custom(name)
    if custom is not None:
        from components.custom import Custom
        return Custom(name, bar)
    if not name.isidentifier():
        raise ValueError('组件名不对：%r' % name)
    face = bar.settings.bar['face']
    if face in ('words', 'stickers', 'fused'):                      # drawn by the bar itself
        FACES = importlib.import_module('components.' + face).FACES
        if name in FACES:
            return FACES[name](name, bar)
    module = importlib.import_module('components.' + name)
    return module.COMPONENT(name, bar)
