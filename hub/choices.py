"""What the owner chose for each app, and "I stopped this myself"."""
import os
import threading

from hub import files

FIELDS = ('autostart', 'keep_on', 'tidy', 'tell', 'stopped')


class Choices:
    def __init__(self, folder, apps):
        self._path, self._lock = os.path.join(folder, 'choices.json'), threading.Lock()
        self._usual = {a['id']: self._usually(a) for a in apps}
        self._saved = self._read()

    @staticmethod
    def _usually(app):
        return {'autostart': bool(app.get('autostart')), 'keep_on': bool(app.get('keep_on')), 'tidy': False,
                'tell': bool(app.get('auto') or app.get('keep_on')), 'stopped': False}

    def know(self, app):
        self._usual = {**self._usual, app['id']: self._usually(app)}

    def _read(self):
        saved = files.read(self._path, {})
        try:
            return {k: {f: bool(v[f]) for f in FIELDS if f in v} for k, v in saved.get('apps', {}).items()} | {'': saved.get('boot')}
        except (TypeError, AttributeError):
            os.replace(self._path, self._path + '.broken')
            return {'': None}

    def _write(self):
        files.write(self._path, {'boot': self._saved[''], 'apps': {k: v for k, v in self._saved.items() if k}})

    def of(self, app_id):
        return {**self._usual[app_id], **self._saved.get(app_id, {})}

    def set(self, app_id, **changes):
        with self._lock:
            self._saved = {**self._saved, app_id: {**self._saved.get(app_id, {}), **changes}}
            self._write()

    def _after_boot(self, app_id, saved):
        """An app the owner turned off stays off, unless it was chosen to start with the computer."""
        chosen = {**self._usual.get(app_id, {}), **saved}.get('autostart')
        return {**saved, 'stopped': False} if chosen else saved

    def is_new_start(self, booted):
        """True once each time the computer has been turned on. The clock may drift a little."""
        with self._lock:
            last = self._saved['']
            if last is not None and abs(last - booted) < 180:
                return False
            self._saved = {'': booted, **{k: self._after_boot(k, v) for k, v in self._saved.items() if k}}
            self._write()
            return last is not None
