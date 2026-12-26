"""The weather, from open-meteo.com. The place is the city from the settings, or [weather] latitude / longitude in config.toml.

Only the position leaves this computer, rounded to about a kilometre, and the name of the city once, to look it up.
"""
import json
import os
import threading
import time
import urllib.parse
import urllib.request

from settings import STATE, read_json, table

FILE = STATE / 'archipel/weather.json'
PLACE = STATE / 'archipel/location.json'            # {address, latitude, longitude} of the city looked up last
URL = 'https://api.open-meteo.com/v1/forecast?'
CITIES = 'https://geocoding-api.open-meteo.com/v1/search?'
CURRENT = dict(temperature_2m='temperature_c', apparent_temperature='apparent_temperature_c', wind_speed_10m='wind_speed_kmh',
               wind_direction_10m='wind_direction_deg', weather_code='weather_code', is_day='is_day', uv_index='uv_index',
               relative_humidity_2m='relative_humidity_percent', time='time_iso')
HOURLY = dict(temperature_2m='temperature_c', relative_humidity_2m='relative_humidity_percent', weather_code='weather_code',
              precipitation_probability='precipitation_probability_percent', is_day='is_day', wind_speed_10m='wind_speed_kmh',
              time='time_iso')
DAILY = dict(temperature_2m_max='temperature_max_c', temperature_2m_min='temperature_min_c', weather_code='weather_code',
             sunrise='sunrise_iso', sunset='sunset_iso', time='date_iso')
EVERY = 30 * 60


def convert(raw):
    """open-meteo's answer in the format the clock island reads."""
    def rows(part, names):
        return [{mine: (bool(v) if mine == 'is_day' else v) for (his, mine), v in zip(names.items(), values)}
                for values in zip(*(raw[part][k] for k in names))]
    current = {mine: raw['current'][his] for his, mine in CURRENT.items()}
    current['is_day'] = bool(current['is_day'])
    return dict(snapshot=dict(current=current, forecast_hours=rows('hourly', HOURLY), forecast_days=rows('daily', DAILY),
                              fetched_at=int(time.time()), timezone=raw.get('timezone'), valid=True,
                              utc_offset_seconds=raw.get('utc_offset_seconds')))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False))
    os.replace(tmp, path)


class Service:
    def __init__(self, host):
        self.host, self.next, self.busy, self.error = host, 0.0, False, ''
        self.last, self.known, self.force = None, False, False

    def place(self):
        """(latitude, longitude), the name of a city that has to be looked up first, or None."""
        mine = dict(table(self.host.settings.store.get('weather')), **table(self.host.settings.mine.get('weather')))
        cached = read_json(PLACE)
        city = table(self.host.settings.store.get('location')).get('address')
        city = city.strip() if isinstance(city, str) else ''
        if mine.get('latitude') not in (None, '') and mine.get('longitude') not in (None, ''):
            src = mine
        elif city and city != cached.get('address'):
            return city
        else:
            src = cached
        try:
            return round(float(src['latitude']), 2), round(float(src['longitude']), 2)
        except (KeyError, TypeError, ValueError):
            return None

    def interval(self):
        w = dict(table(self.host.settings.store.get('weather')), **table(self.host.settings.mine.get('weather')))
        mins = w.get('interval_min')
        return max(300, min(7200, int(float(mins) * 60))) if isinstance(mins, (int, float)) and mins > 0 else EVERY

    def tick(self, now, alone):
        place = self.place()
        if place != self.last:                         # another city: do not wait for the old weather to grow old
            self.last, self.next = place, 0.0
            self.force = self.force or self.known
        self.known = True
        if not alone or self.busy or now < self.next or place is None:
            return
        if not self.force and time.time() - self.fetched(FILE) < self.interval() and not isinstance(place, str):
            self.next = now + 60
            return
        self.busy, self.force = True, False
        threading.Thread(target=self.fetch, args=(place,), daemon=True).start()

    @staticmethod
    def get(url, query):
        request = urllib.request.Request(url + urllib.parse.urlencode(query, safe=','), headers={'User-Agent': 'weather-widget'})
        with urllib.request.urlopen(request, timeout=20) as r:
            return json.load(r)

    def find(self, city):
        hits = self.get(CITIES, dict(name=city, count=1, language='zh', format='json')).get('results')
        if not hits:
            raise LookupError(city)
        save(PLACE, dict(address=city, latitude=hits[0]['latitude'], longitude=hits[0]['longitude']))
        self.last = round(hits[0]['latitude'], 2), round(hits[0]['longitude'], 2)
        return self.last

    @staticmethod
    def fetched(path):
        v = table(read_json(path).get('snapshot')).get('fetched_at')
        return v if isinstance(v, (int, float)) else 0

    def fetch(self, place):
        try:
            if isinstance(place, str):
                place = self.find(place)
            keys = lambda names: ','.join(k for k in names if k != 'time')
            save(FILE, convert(self.get(URL, dict(latitude=place[0], longitude=place[1], current=keys(CURRENT), hourly=keys(HOURLY),
                                                  daily=keys(DAILY), forecast_days=7, timezone='auto'))))
            self.error, self.next = '', time.monotonic() + 60
        except Exception as e:                           # no network, no such city, an odd answer: again in five minutes
            self.error, self.next = type(e).__name__, time.monotonic() + 300
        self.busy = False

    def state(self):
        return dict(fetched=self.fetched(FILE), error=self.error)
