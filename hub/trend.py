"""Remembers the last hours of use for each app, one point a minute."""
import time

from hub import files

POINTS, SAVE_EVERY = 180, 600


class Trend:
    def __init__(self, clock=time.time, path=None):
        self._clock, self._path, self._saved = clock, path, clock()
        since = clock() - POINTS * 60
        saved = files.read(path, {}) if path else {}
        self._points = {k: tuple(p for p in v if p[0] > since) for k, v in saved.items()}

    def add(self, uses):
        now = self._clock()
        self._points = {k: self._extend(self._points.get(k, ()), now, u) for k, u in uses.items()}
        if self._path and now - self._saved > SAVE_EVERY:
            self._saved = now
            files.write(self._path, self._points)

    @staticmethod
    def _extend(points, now, use):
        point = (round(now), use['cpu'], use['memory'], use['gpu'], use['gpu_memory'])
        if points and now - points[-1][0] < 60:
            return points
        return (*points, point)[-POINTS:]

    def all(self):
        return {k: list(v) for k, v in self._points.items()}
