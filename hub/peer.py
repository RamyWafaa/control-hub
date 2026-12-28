"""The hub on the other computer, reached over the private Tailscale network."""
import http.client
import json
import logging
import threading
import time
import urllib.error
import urllib.request

from hub import catalog
from hub.link import LinkProblem, Refused

LOOK, PRESS = 8, 60  # seconds
log = logging.getLogger('hub')


def _fetch(url, body, watched, timeout):
    headers = {'X-Control-Hub': '1', **({'X-Watched': '1'} if watched else {})}
    request = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as err:
        with err:
            return json.load(err)


class Peer:
    def __init__(self, machine, apps, settings, fetch=_fetch):
        self.machine, self.id, self.name = machine, machine['id'], machine['name']
        self.apps = {a['id']: catalog.for_page(a) for a in apps}
        self._every, self._idle, self._fetch = settings['refresh_seconds_watched'], settings['refresh_seconds_idle'], fetch
        self._wake, self._watched_at = threading.Event(), 0
        self._view, self._at, self._error = None, 0, ''

    def run(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                self.refresh()
            except Exception:
                log.exception('Asking the hub on the %s failed', self.name)
            self._wake.wait(self._every / 2 if time.time() - self._watched_at < 30 else self._idle)
            self._wake.clear()

    def watched(self):
        if time.time() - self._watched_at > 30:
            self._wake.set()
        self._watched_at = time.time()

    def _call(self, path, body=None, timeout=LOOK):
        try:
            reply = self._fetch(self.machine['address'] + path, body, time.time() - self._watched_at < 30, timeout)
            ok, data, error = reply['ok'], reply['data'], reply['error']
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as err:
            raise LinkProblem(f'The {self.name} does not answer. It may be off or not connected to the internet.') from err
        if not ok:
            raise Refused(error)
        return data

    def refresh(self):
        try:
            view = self._call('/api/local')
            self.apps = {a['id']: a for a in view['apps']}
            self._view, self._at, self._error = view, time.time(), ''
        except (LinkProblem, Refused) as err:
            self._error = str(err)

    def view(self):
        if self._view and not self._error:
            return self._view
        blank = {'status': None, 'busy': None, 'last': None, 'missing': False, 'autostart': False, 'keep_on': False, 'tidy': False, 'tell': False,
                 'stopped': False, 'plans': []}
        return {'computer': {'id': self.id, 'name': self.name, 'address': self.machine['address'], 'error': self._error,
                             'reachable': False if self._error else None, 'at': self._at, 'time': time.time(),
                             'machine': None, 'process_count': 0, 'starting_all': False, 'paused': 0, 'full_in': {}},
                'apps': [{**a, **blank} for a in self.apps.values()]}

    def detail(self, what):
        return self._call(f'/api/local/{what}')

    def _press(self, path, body):
        data = self._call(path, body, PRESS)
        self.refresh()
        return data

    def act(self, app_id, action):
        self._press('/api/action', {'app': app_id, 'action': action})

    def choose(self, app_id, field, value):
        self._press('/api/choice', {'app': app_id, 'field': field, 'value': value})

    def set_startup(self, item, enabled):
        self._press('/api/startup', {'machine': self.id, 'item': item, 'enabled': enabled})

    def plan(self, app_id, action, at, days):
        self._press('/api/plan', {'app': app_id, 'action': action, 'time': at, 'days': days})

    def drop_plan(self, app_id, plan_id):
        self._press('/api/plan/remove', {'app': app_id, 'id': plan_id})

    def pause(self, hours):
        self._press('/api/pause', {'machine': self.id, 'hours': hours})

    def logs(self, app_id):
        return self._call('/api/logs', {'app': app_id}, PRESS)

    def find(self):
        return self._call('/api/find', {'machine': self.id}, 100)

    def add(self, names):
        return self._press('/api/add', {'machine': self.id, 'apps': names})

    def remove(self, app_id):
        self._press('/api/remove', {'app': app_id})

    def share(self, records):
        self._call('/api/local/share', {'records': records})

    def hello(self):
        return self._call('/api/local/hello', timeout=5)

    def meet(self, address):
        self._call('/api/local/meet', {'address': address}, 20)

    def free(self, what):
        return self._press('/api/free', {'machine': self.id, 'what': what})

    def start_missing(self):
        return self._press('/api/local/start-missing', {})
