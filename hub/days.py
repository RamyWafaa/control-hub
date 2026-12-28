"""Two months of history, one line a day: how long each app was on, and how full the drives were."""
import threading
import time
from datetime import date, datetime, timedelta

from hub import files

KEEP, LONGEST_GAP, SAVE_EVERY = 60, 180, 300
ENOUGH, SOON = 4, 30  # days: needed for a forecast, and how far it looks ahead


class Days:
    def __init__(self, path, clock=time.time):
        self._path, self._clock, self._lock = path, clock, threading.Lock()
        self._days, self._last, self._saved = files.read(path, {}), None, clock()

    def add(self, states, disks, on):
        now = self._clock()
        passed = min(now - self._last, LONGEST_GAP) if self._last and now > self._last else 0
        self._last, today = now, datetime.fromtimestamp(now).date().isoformat()
        with self._lock:
            old = self._days.get(today, {'apps': {}, 'disks': {}})
            apps = {k: self._more(old['apps'].get(k, [0, 0]), passed, s['state'] in on) for k, s in states.items()}
            day = {'apps': {**old['apps'], **apps}, 'disks': {d['name']: d['free'] for d in disks}}
            days = {**self._days, today: day}
            self._days = {k: days[k] for k in sorted(days)[-KEEP:]}
            if now - self._saved > SAVE_EVERY:
                self._saved = now
                files.write(self._path, self._days)

    @staticmethod
    def _more(times, passed, is_on):
        return [round(times[0] + (passed if is_on else 0)), round(times[1] + passed)]

    def of_apps(self):
        """For each app the last 30 days: [day, part of the day it was on, or None if nobody looked]."""
        today = datetime.fromtimestamp(self._clock()).date()
        names = [(today - timedelta(days=n)).isoformat() for n in range(29, -1, -1)]
        ids = {i for d in self._days.values() for i in d['apps']}

        def share(day, app_id):
            on, seen = self._days.get(day, {'apps': {}})['apps'].get(app_id, (0, 0))
            return round(on / seen, 4) if seen else None
        return {i: [[n, share(n, i)] for n in names] for i in ids}

    def full_in(self):
        """Drive -> days until it is full, if it keeps filling as it did in the last two weeks."""
        recent = sorted(self._days)[-14:]
        found = {}
        for drive in (self._days[recent[-1]]['disks'] if recent else {}):
            points = [(date.fromisoformat(d).toordinal(), self._days[d]['disks'][drive]) for d in recent if drive in self._days[d]['disks']]
            if len(points) < ENOUGH:
                continue
            middle_x, middle_y = (sum(p[i] for p in points) / len(points) for i in (0, 1))
            slope = sum((x - middle_x) * (y - middle_y) for x, y in points) / sum((x - middle_x) ** 2 for x, _ in points)
            left = points[-1][1] / -slope if slope < 0 else None
            if left is not None and left <= SOON:
                found[drive] = round(left)
        return found
