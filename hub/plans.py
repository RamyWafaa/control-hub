"""What this computer's hub should do at certain times, and until when it should do nothing by itself."""
import re
import threading
import time
import uuid
from datetime import datetime

from hub import files

LATE = 15 * 60  # a plan that was missed by more than this is skipped
MOST = 40


class Plans:
    def __init__(self, path, clock=time.time):
        self._path, self._clock, self._lock = path, clock, threading.Lock()
        saved = files.read(path, {})
        self._list, self._paused = tuple(saved.get('plans', ())), saved.get('paused', 0)

    def _save(self, plans=None, paused=None):
        plans, paused = self._list if plans is None else tuple(plans), self._paused if paused is None else paused
        files.write(self._path, {'plans': plans, 'paused': paused})
        self._list, self._paused = plans, paused

    def of(self, app_id):
        return [{k: p[k] for k in ('id', 'action', 'time', 'days')} for p in self._list if p['app'] == app_id]

    def add(self, app_id, action, at, days):
        good = (re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', at) and isinstance(days, list) and days
                and all(type(d) is int and 0 <= d <= 6 for d in days))
        if not good or action not in ('start', 'stop', 'restart') or len(self._list) >= MOST:
            raise ValueError('This plan is not complete.')
        with self._lock:
            self._save(plans=(*self._list, {'id': uuid.uuid4().hex[:12], 'app': app_id, 'action': action, 'time': at,
                                            'days': sorted(set(days)), 'made': self._clock(), 'done': 0}))

    def remove(self, app_id, plan_id):
        with self._lock:
            self._save(plans=[p for p in self._list if (p['app'], p['id']) != (app_id, plan_id)])

    @property
    def paused(self):
        """Until when, or 0."""
        return self._paused if self._paused > self._clock() else 0

    def pause(self, hours):
        with self._lock:
            self._save(paused=self._clock() + hours * 3600 if hours else 0)

    def due(self):
        """The plans whose time has just come. Each is given out once."""
        now = self._clock()
        today = datetime.fromtimestamp(now)
        found = []
        for plan in self._list:
            hour, minute = map(int, plan['time'].split(':'))
            at = today.replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()
            if today.weekday() in plan['days'] and 0 <= now - at < LATE and plan['done'] < at and plan['made'] <= at + 60:
                found.append(plan)
        if found:
            with self._lock:
                done = {p['id'] for p in found}
                self._save(plans=[{**p, 'done': now} if p['id'] in done else p for p in self._list])
        return found
