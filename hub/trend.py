"""Remembers the last hours of use for each app, one point a minute, only in memory."""
import time

POINTS = 180


class Trend:
    def __init__(self, clock=time.time):
        self._clock, self._points = clock, {}

    def add(self, uses):
        now = self._clock()
        self._points = {k: self._extend(self._points.get(k, ()), now, u) for k, u in uses.items()}

    @staticmethod
    def _extend(points, now, use):
        point = (round(now), use['cpu'], use['memory'], use['gpu'], use['gpu_memory'])
        if points and now - points[-1][0] < 60:
            return points
        return (*points, point)[-POINTS:]

    def all(self):
        return {k: list(v) for k, v in self._points.items()}
