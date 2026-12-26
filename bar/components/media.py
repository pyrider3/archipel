import time

import spectrum
from components.base import CanvasComponent


class Media(CanvasComponent):
    plugin, plugin_id, widget = 'media-capsule', 'pyrider3/media-capsule', 'media-capsule'
    state, canvas, island = 'media-capsule', 'media_canvas.py', 'media_island.py'

    def __init__(self, name, bar):
        super().__init__(name, bar)
        self.padding = self.num('capsule_padding', 0, 0, 40)
        self.input = dict(spectrum=[], stamp=0, hovered=False, command_serial=0)
        self.push()

    def push(self):
        self.send(accent=self.colors['accent'], text=self.colors['text'], plain=self.bar.settings.look[0], max_width=self.num('max_width', 360, 96, 720),
                  title_scroll=self.opts.get('title_scroll', 'hover'), scroll_speed=self.num('scroll_speed', 22, 8, 60))

    def changed(self):
        super().changed()
        self.padding = self.num('capsule_padding', 0, 0, 40)
        self.push()

    def width(self):
        return super().width() if self.status.get('available') is not False else 0

    def tick(self, now):
        before = self.status.get('available')
        super().tick(now)
        if self.status.get('available') != before:
            self.bar.frame()
        player = self.status.get('player')
        playing = isinstance(player, dict) and player.get('playing') is True
        wanted = playing and self.opts.get('audio_spectrum') is not False
        spectrum.want(self, int(self.num('audio_spectrum_bands', 20, 8, 64)) if wanted else 0, self.on_spectrum)

    def on_spectrum(self, bands):
        self.send(spectrum=bands, stamp=time.time())

    def move(self, x, y):
        if not self.hovered:
            self.send(hovered=True)
        super().move(x, y)

    def leave(self):
        super().leave()
        self.send(hovered=False)

    def click(self, button, x, y):
        if button == 1:
            self.command('toggle')
        elif button in (2, 3):
            self.send(command='Next' if button == 2 else 'PlayPause', command_serial=self.input['command_serial'] + 1)

    def tooltip(self):
        return (super().tooltip() or '读取播放器…') + '\n点击打开播放面板 · 中键下一首 · 右键播放/暂停'

    def stop(self):
        spectrum.want(self, 0, None)
        super().stop()


COMPONENT = Media
