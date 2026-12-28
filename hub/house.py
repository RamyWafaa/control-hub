"""All computers together: what the page talks to, and what sends messages to the phone."""
import logging
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from hub.link import LinkProblem, Refused
from hub.monitor import ACTION_LIMIT, GB, GONE, ON, Busy

AWAY_AFTER, TICK, SHARE_AGAIN = 300, 20, 3600
log = logging.getLogger('hub')


class House:
    def __init__(self, own, others, shared, notifier, family=None, save_apps=lambda apps: None):
        self.own, self.sides = own, {s.id: s for s in (own, *others)}
        self.shared, self.notifier, self.family, self._save_apps = shared, notifier, family, save_apps
        self._sent, self._away, self._running = {}, {}, threading.Lock()
        own.tell = notifier.tell

    def run(self):
        for side in self.sides.values():
            side.run()
        self.notifier.run()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                self.tick()
            except Exception:
                log.exception('The regular round failed')
            time.sleep(TICK)

    def tick(self):
        self._watch_others()
        self._share()
        self.notifier.tick(self.summary)

    @property
    def others(self):
        return [s for s in self.sides.values() if s is not self.own]

    def side_of(self, app_id):
        return next((s for s in self.sides.values() if app_id in s.apps), None)

    def overview(self):
        for side in self.sides.values():
            side.watched()
        return self._overview()

    def _overview(self):
        views = [s.view() for s in sorted(self.sides.values(), key=lambda s: s.id)]
        return {'here': self.own.id, 'computers': [v['computer'] for v in views], 'apps': [a for v in views for a in v['apps']],
                'sets': self.sets()}

    def detail(self, what):
        """From each computer that answers; None for one that does not."""
        def ask(side):
            try:
                return side.detail(what)
            except (LinkProblem, Refused):
                return None
        with ThreadPoolExecutor(len(self.sides)) as pool:
            return dict(zip(self.sides, pool.map(ask, self.sides.values())))

    def start_missing(self):
        return [app_id for side in self.sides.values() if side.view()['computer']['reachable'] for app_id in side.start_missing()]

    # the other computers

    def _watch_others(self):
        for side in self.others:
            reachable, since = side.view()['computer']['reachable'], self._away.get(side.id)
            if reachable:
                self._away = {k: v for k, v in self._away.items() if k != side.id}
                if since and since['told']:
                    self.notifier.tell('computer', f'The {side.name} answers again', '')
            elif reachable is False:
                since = since or {'at': time.time(), 'told': False}
                told = since['told'] or time.time() - since['at'] > AWAY_AFTER
                if told and not since['told']:
                    self.own.history.add('problem', f'The {side.name} does not answer')
                    if not self.own.plans.paused:
                        self.notifier.tell('computer', f'The {side.name} does not answer', 'It may be off or without internet.')
                self._away = {**self._away, side.id: {**since, 'told': told}}

    def _share(self):
        """Give the others what changed here, and everything once an hour in case one missed something."""
        records = self.shared.everything()
        version = (frozenset((k, r['changed']) for k, r in records.items()), int(time.time() / SHARE_AGAIN))
        for side in self.others:
            if records and self._sent.get(side.id) != version and side.view()['computer']['reachable']:
                try:
                    side.share(records)
                    self._sent = {**self._sent, side.id: version}
                except (LinkProblem, Refused) as err:
                    log.info('The %s did not take the shared list: %s', side.name, err)

    def join(self, machine, side):
        """A computer that was found becomes part of the hub."""
        if side.id not in self.sides:
            self.sides = {**self.sides, side.id: side}
            side.run()
            self.own.history.add('good', f"The {machine['name']} joined the hub")

    # sets of apps

    def sets(self):
        return sorted(({'id': k, **v} for k, v in self.shared.all('set').items()), key=lambda s: s['name'].lower())

    def save_set(self, name, apps, set_id=None):
        known = [a for a in dict.fromkeys(apps) if isinstance(a, str) and self.side_of(a)]
        if not known:
            raise Refused('Choose at least one app.')
        if set_id is not None and set_id not in self.shared.all('set'):
            raise Refused('This set does not exist any more.')
        self.shared.put('set', set_id or uuid.uuid4().hex[:12], {'name': name, 'apps': known})

    def remove_set(self, set_id):
        if not re.fullmatch(r'[\w-]{1,64}', set_id) or set_id not in self.shared.all('set'):
            raise Refused('This set does not exist any more.')
        self.shared.put('set', set_id, None)

    def run_set(self, set_id, action):
        found = self.shared.all('set').get(set_id)
        if not found:
            raise Refused('This set does not exist any more.')
        if not self._running.acquire(blocking=False):
            raise Busy('It is still busy with the last set.')
        apps = found['apps'] if action == 'start' else found['apps'][::-1]
        self.own.history.add('button', f"{'Turning on' if action == 'start' else 'Turning off'} the set {found['name']}")
        threading.Thread(target=self._run_set, args=(apps, action), daemon=True).start()

    def _run_set(self, apps, action):
        """One after the other. Whatever is already so, or does not fit, is left alone."""
        try:
            for app_id in apps:
                side = self.side_of(app_id)
                view = side.view() if side else None
                app = next((a for a in view['apps'] if a['id'] == app_id), None) if view else None
                if not app or not app['status'] or app['status']['state'] not in (GONE if action == 'start' else ON):
                    continue
                if not app['can_start' if action == 'start' else 'can_stop']:
                    continue
                machine = view['computer']['machine']
                if action == 'start' and (app.get('needs') or {}).get('memory', 0) * GB > machine['memory_total'] - machine['memory_used']:
                    self.own.history.add('problem', f"{app['name']} on the {side.name} was not turned on, because there is not enough free memory", app_id)
                    continue
                try:
                    worker = side.act(app_id, action)
                    if worker:
                        worker.join()
                    else:
                        self._wait_for(side, app_id)
                except (LinkProblem, Refused, Busy) as err:
                    self.own.history.add('problem', f"{app['name']} on the {side.name}: {err}", app_id)
        finally:
            self._running.release()

    def _wait_for(self, side, app_id, every=2):
        """Until another computer is done with this app, so heavy apps do not start all at once."""
        end = time.time() + ACTION_LIMIT
        while time.time() < end:
            side.refresh()
            app = next((a for a in side.view()['apps'] if a['id'] == app_id), None)
            if not app or not app['busy']:
                return
            time.sleep(every)

    # apps added on the page

    def add(self, names):
        return self.own.add(names, self._save_apps)

    def remove(self, app_id):
        self.own.remove(app_id, self._save_apps)

    # the daily summary

    def summary(self):
        """Title, text and the page to open."""
        view = self._overview()
        away = [c['name'] for c in view['computers'] if not c['reachable']]
        wrong = [a['name'] for a in view['apps'] if a['missing'] or (a['status'] or {}).get('state') in ('not_answering', 'problem')]
        on = sum((a['status'] or {}).get('state') in ON for a in view['apps'])
        day_ago = time.time() - 86400
        problems = sum(e['kind'] == 'problem' and e['time'] > day_ago
                       for events in self.detail('history').values() for e in events or [])
        room = [f"{c['name']}: {(c['machine']['memory_total'] - c['machine']['memory_used']) / GB:.0f} GB memory free" for c in view['computers'] if c['machine']]
        full = [f"drive {d} on the {c['name']} is full in about {n} days" for c in view['computers'] for d, n in (c.get('full_in') or {}).items() if n <= 14]
        title = (f"The {' and the '.join(away)} does not answer" if away else f"{len(wrong)} {'app needs' if len(wrong) == 1 else 'apps need'} you" if wrong else 'All good')
        parts = [', '.join(wrong), f"{on} of {len(view['apps'])} apps are on", f"{problems} problems since yesterday" if problems else '', *room, *full]
        return title, '. '.join(p for p in parts if p) + '.', 'activity' if problems else 'apps'
