"""What happened and when, kept in one small file."""
import json
import os
import threading
import time

KEEP = 2000


class History:
    def __init__(self, path):
        self._path, self._lock = path, threading.Lock()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._events = self._read()

    def _read(self):
        if not os.path.exists(self._path):
            return ()
        events = []
        with open(self._path, encoding='utf-8') as file:
            for line in file:
                try:
                    events.append(json.loads(line))
                except ValueError:
                    continue  # a line cut short when the computer went off
        return tuple(events[-KEEP:])

    def add(self, kind, text, app=None):
        event = {'time': time.time(), 'kind': kind, 'text': text, 'app': app}
        with self._lock:
            self._events = (*self._events, event)[-KEEP:]
            if os.path.exists(self._path) and os.path.getsize(self._path) > 1_000_000:
                self._rewrite()
            else:
                with open(self._path, 'a', encoding='utf-8') as file:
                    file.write(json.dumps(event) + '\n')

    def _rewrite(self):
        with open(self._path + '.new', 'w', encoding='utf-8') as file:
            file.writelines(json.dumps(e) + '\n' for e in self._events)
        os.replace(self._path + '.new', self._path)

    def latest(self, count=200):
        return list(reversed(self._events[-count:]))
