"""Watches this computer's own apps, carries out the buttons, and keeps chosen apps on."""
import logging
import threading
import time

from hub import alerts, catalog
from hub.link import LinkProblem, Refused

ACTION_LIMIT = 1100  # some apps take many minutes to finish what they are doing before they stop
STARTUP_EVERY = 300
SETTLE = 90          # after turning on, let Windows start its own things first
LOCK_WITHIN = 900               # seconds after a restart in which an automatic sign-in is locked again
TRIES, TRIES_WITHIN = 3, 3600
TOLD_AGAIN = 1800     # seconds before the same app is worth another message
BUSY_CPU, BUSY_GPU = 1, 3        # percent; below both an app counts as quiet
QUIET, QUIET_ITSELF = 600, 1800  # seconds before a button, or the hub itself, may free an engine
LOW = 0.1                        # part of the memory that is still free
WORTH_IT = 2 * 1024 ** 3
GB = 1024 ** 3
WORDS = {'running': 'is running', 'not_answering': 'is on but not answering', 'off': 'is off',
         'on_schedule': 'is working on schedule', 'problem': 'has a problem', 'switched_off': 'is switched off'}
DONE = {'start': 'Started', 'stop': 'Stopped', 'restart': 'Restarted'}
ON, GONE = ('running', 'on_schedule', 'not_answering'), ('off', 'switched_off')
log = logging.getLogger('hub')


class Busy(Exception):
    pass


class Monitor:
    def __init__(self, machine, apps, link, history, choices, trend, settings, plans, days, watch):
        self.machine, self.id, self.name = machine, machine['id'], machine['name']
        self.apps = {a['id']: a for a in apps}
        self.link, self.history, self.choices, self.trend = link, history, choices, trend
        self.plans, self.days, self._watch, self._ignore = plans, days, watch, settings.get('ignore', '')
        self.tell = lambda kind, title, text, page='apps': None  # the house puts the messenger here
        self._told, self._found = {}, {}
        self._every, self._idle = settings['refresh_seconds_watched'], settings['refresh_seconds_idle']
        self._lock, self._wake = threading.Lock(), threading.Event()
        self._at, self._error, self._data, self._startup, self._startup_at = 0, '', None, None, 0
        self._busy, self._results, self._settled, self._seen = {}, {}, {}, {}
        self._watched_at, self._starting_all = 0, False
        self._to_start, self._tries, self._report = None, {}, False
        self._to_lock = False
        self._worked, self._freed, self._freeing = {}, {}, threading.Lock()

    # looking

    def run(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                self.refresh()
            except Exception:
                log.exception('Checking %s failed', self.name)
            watched = time.time() - self._watched_at < 30
            self._wake.wait(self._every if watched or self._to_lock else self._idle)
            self._wake.clear()

    def watched(self):
        """Somebody is looking at the page, so look more often for a while."""
        if time.time() - self._watched_at > 30:
            self._wake.set()
        self._watched_at = time.time()

    def refresh(self):
        try:
            data = self.link.ask('snapshot', apps=list(self.apps.values()))
        except (LinkProblem, Refused) as err:
            if 'in time' in str(err) and not self._busy:
                self.link.drop()
            self._error = str(err)
            return
        self._data, self._at, self._error = data, time.time(), ''
        self.trend.add({k: s['use'] for k, s in data['apps'].items() if s.get('use')})
        self._note_work(data['apps'])
        self.days.add(data['apps'], data['machine'].get('disks') or [], ON)
        with self._lock:
            for app_id, state in data['apps'].items():
                if app_id in self.apps:
                    self._notice(app_id, state['state'])
        self._look_after(data)
        if time.time() - self._startup_at > STARTUP_EVERY:
            self._refresh_startup_quietly()

    def refresh_startup(self):
        self._startup, self._startup_at = self.link.ask('startup_list'), time.time()

    def _refresh_startup_quietly(self):
        try:
            self.refresh_startup()
        except (LinkProblem, Refused) as err:
            self._startup_at = time.time()
            log.warning('The startup list could not be read: %s', err)

    def _notice(self, app_id, state):
        """Write a change down once it has been seen twice, so a short hiccup does not fill the history."""
        settled, seen = self._settled.get(app_id), self._seen.get(app_id)
        self._seen = {**self._seen, app_id: state}
        if state == settled or (settled is not None and state != seen):
            return
        self._settled = {**self._settled, app_id: state}
        if settled is not None and app_id not in self._busy:
            good = state in ('running', 'on_schedule')
            self.history.add('good' if good else 'change', f'{self._label(app_id)} {WORDS[state]}', app_id)
            self._message(app_id, state, good)

    def _message(self, app_id, state, good):
        """A message for the phone: when it goes wrong, and once when it is good again."""
        choice, told = self.choices.of(app_id), self._told.get(app_id, 0)
        if self.plans.paused or not choice['tell'] or choice['stopped']:
            return
        if good and told:
            self._told = {k: v for k, v in self._told.items() if k != app_id}
            self.tell('app', f'{self._label(app_id)} works again', '')
        elif not good and time.time() - told > TOLD_AGAIN:
            self._told = {**self._told, app_id: time.time()}
            back = choice['keep_on'] and state in GONE
            self.tell('app', f'{self._label(app_id)} {WORDS[state]}', 'The hub turns it on again.' if back else 'Open the hub to turn it on.')

    def _warn(self, data):
        points = self.trend.all()
        growing = {k: self._label(k) for k in self.apps if alerts.grows(points.get(k, []))}
        for title, text in self._watch.look(data['machine'], self.days.full_in(), growing):
            self.history.add('problem', f'{title}. {text}')
            if not self.plans.paused:
                self.tell('room', title, text, 'memory')

    def _label(self, app_id):
        return f"{self.apps[app_id]['name']} on the {self.name}"

    # freeing memory, only from engines that have been quiet for a while

    def _note_work(self, states):
        now = time.time()
        busy = {k for k, s in states.items() if s['state'] not in ON or s['use']['cpu'] >= BUSY_CPU or s['use']['gpu'] >= BUSY_GPU}
        self._worked = {k: now if k in busy else self._worked.get(k, now) for k in states}

    def quiet(self, app_id):
        """Seconds since it last worked, as far as this hub has seen."""
        return time.time() - self._worked.get(app_id, time.time())

    def free(self, what):
        """`what` is an app with an engine that can put its models away, or "leftovers"."""
        app = self.apps.get(what)
        if what != 'leftovers':
            if not app or not app.get('free'):
                raise Refused('This app cannot give memory back without stopping.')
            if self.quiet(what) < QUIET:
                raise Refused('It has not been quiet for 10 minutes yet, so it was left alone.')
            if what in self._busy:
                raise Busy('It is still busy with the last button you pressed.')
        if not self._freeing.acquire(blocking=False):
            raise Busy('It is already freeing memory.')
        try:
            done = self.link.ask('free_engine', app=app) if app else self.link.ask('end_leftovers')
        finally:
            self._freeing.release()
        self._freed = {**self._freed, what: time.time()}
        self.history.add('button', f"{self._label(what) if app else f'Forgotten programs on the {self.name}'}: {done['message']}", what)
        self._wake.set()
        return done

    def _tidy(self, data):
        """When memory runs low, free the engines the owner chose for this. Each one once per quiet time."""
        machine = data['machine']
        if self._busy or machine['memory_used'] < machine['memory_total'] * (1 - LOW):
            return
        for app_id, app in self.apps.items():
            state = data['apps'].get(app_id)
            if (state and app.get('free') and self.choices.of(app_id)['tidy'] and state['state'] == 'running' and state['use']['memory'] > WORTH_IT
                    and self.quiet(app_id) > QUIET_ITSELF and self._freed.get(app_id, 0) < self._worked[app_id]):
                self._freed = {**self._freed, app_id: time.time()}
                try:
                    self.free(app_id)
                except (LinkProblem, Refused, Busy) as err:
                    log.info('%s was not freed: %s', app_id, err)
                return

    def memory(self):
        look = self.link.ask('tidy_look', apps=list(self.apps.values()))
        return {**look, 'quiet': {k: round(self.quiet(k)) for k in self.apps}, 'quiet_needed': QUIET,
                'programs': (self._data or {}).get('processes', [])}

    # looking after the apps the owner chose

    def _look_after(self, data):
        machine = data['machine']
        if self._to_start is None:
            fresh = self.choices.is_new_start(machine['booted'])
            self._to_start = {i for i in self.apps if self.choices.of(i)['autostart']} if fresh else set()
            if fresh:
                self.history.add('good', f'The {self.name} was turned on')
                self._report, self._to_lock = True, bool(machine.get('signs_in_itself'))
        self._lock_screen(machine)
        if machine['time'] - machine['booted'] < SETTLE:
            return
        self._warn(data)
        if self._report:
            self._report = False
            self._tell_restart(data)
        if self.plans.paused:
            return
        self._tidy(data)
        for plan in self.plans.due():
            self._carry_out(plan, data)
        for app_id, status in data['apps'].items():
            if app_id not in self.apps:
                continue
            if status['state'] in ON:
                self._to_start = self._to_start - {app_id}
            elif self._should_start(app_id, status, machine):
                return  # one at a time; the next look takes the next one

    def _lock_screen(self, machine):
        """Windows signed in by itself after a restart, so that the apps can start. Nobody is there, so lock the screen."""
        if not self._to_lock:
            return
        if machine['time'] - machine['booted'] > LOCK_WITHIN:
            self._to_lock = False
        elif machine['signed_in']:
            try:
                self.link.ask('lock_screen')
            except (LinkProblem, Refused) as err:
                log.warning('The screen of %s was not locked yet: %s', self.name, err)
                return
            self._to_lock = False
            self.history.add('good', f'The {self.name} signed in by itself, and the hub locked its screen')

    def _tell_restart(self, data):
        waiting = [self.apps[i]['name'] for i, s in data['apps'].items() if i in self.apps and s['state'] in GONE and s.get('needs_desktop')
                   and not self.choices.of(i)['stopped'] and (self.choices.of(i)['autostart'] or self.choices.of(i)['keep_on'] or self.apps[i].get('auto'))]
        text = f"These wait until somebody signs in: {', '.join(waiting)}" if waiting and not data['machine']['signed_in'] else 'The hub is looking after your apps.'
        self.tell('computer', f'The {self.name} was turned on', text)

    def _carry_out(self, plan, data):
        app_id, action = plan['app'], plan['action']
        state = (data['apps'].get(app_id) or {}).get('state')
        if app_id not in self.apps or (action == 'start') == (state in ON):
            return  # it is already so
        if action == 'start' and self._needs_more(app_id, data['machine']):
            self.history.add('problem', f'{self._label(app_id)} was not turned on by its plan, because there is not enough free memory', app_id)
            return
        self.history.add('change', f"{ {'start': 'Starting', 'stop': 'Stopping', 'restart': 'Restarting'}[action]} {self._label(app_id)}, as planned for {plan['time']}", app_id)
        try:
            self.act(app_id, action)
        except (Busy, Refused) as err:
            self.history.add('problem', f'The plan for {self._label(app_id)} did not run: {err}', app_id)

    def _needs_more(self, app_id, machine):
        return self.apps[app_id].get('needs', {}).get('memory', 0) * GB > machine['memory_total'] - machine['memory_used']

    def _should_start(self, app_id, status, machine):
        """Start it if it was chosen, is really off, and this computer is ready for it. True if started."""
        choice = self.choices.of(app_id)
        first = app_id in self._to_start and choice['autostart']
        if self._busy or not catalog.can_start(self.apps[app_id]) or status['state'] not in GONE:
            return False
        if choice['stopped'] or not (first or (choice['keep_on'] and self._settled.get(app_id) in GONE)):
            return False
        if status['needs_desktop'] and not machine['signed_in']:
            return False
        if self._needs_more(app_id, machine):
            return False  # it waits until there is room
        recent = [t for t in self._tries.get(app_id, ()) if time.time() - t < TRIES_WITHIN]
        self._to_start = self._to_start - {app_id}
        if len(recent) >= TRIES:
            return False
        self._tries = {**self._tries, app_id: (*recent, time.time())}
        why = 'It starts with the hub' if first else 'It had stopped, and you chose to keep it on'
        self.history.add('change', f'Starting {self._label(app_id)}. {why}', app_id)
        if len(recent) == TRIES - 1:
            self.history.add('problem', f'{self._label(app_id)} keeps stopping. The hub will leave it for an hour', app_id)
            if self.choices.of(app_id)['tell']:
                self.tell('app', f'{self._label(app_id)} keeps stopping', 'The hub tried three times and leaves it for an hour.')
        self.act(app_id, 'start')
        return True

    # buttons

    def act(self, app_id, action):
        """Start the work in the background. The page follows it through the overview."""
        app = self.apps[app_id]
        needed = {'start': catalog.can_start(app), 'stop': catalog.can_stop(app),
                  'restart': catalog.can_restart(app)}
        if not needed.get(action):
            raise Refused('The hub cannot do that with this app.')
        with self._lock:
            if app_id in self._busy:
                raise Busy('It is still busy with the last button you pressed.')
            self._busy = {**self._busy, app_id: {'action': action, 'since': time.time()}}
        worker = threading.Thread(target=self._perform, args=(app, action), daemon=True)
        worker.start()
        return worker

    def _perform(self, app, action):
        ok, message, before = False, 'Something unexpected went wrong.', self.choices.of(app['id'])['stopped']
        try:
            self.choices.set(app['id'], stopped=action == 'stop')
            for step in ('stop', 'start') if action == 'restart' else (action,):
                message = self.link.ask(step, timeout=ACTION_LIMIT, app=app, spare=self._others(app))['message']
            ok = True
        except LinkProblem as err:
            message = f'{err} It may be only partly done. Check it here and press the button again if needed.'
        except Refused as err:
            message = str(err)
            self.choices.set(app['id'], stopped=before)
        except Exception:
            log.exception('%s %s failed', action, app['id'])
        finally:
            with self._lock:
                self._busy = {k: v for k, v in self._busy.items() if k != app['id']}
                self._results = {**self._results, app['id']: {'ok': ok, 'message': message, 'action': action, 'time': time.time()}}
            text = f"{DONE[action]} {self._label(app['id'])}" if ok else f"Could not {action} {self._label(app['id'])}: {message}"
            self.history.add('button' if ok else 'problem', text, app['id'])
            self._wake.set()

    def _others(self, app):
        """How to recognise the other apps, so stopping one never takes another with it."""
        return [rule for a in self.apps.values() if a['id'] != app['id'] for rule in a.get('match') or []]

    def _is_missing(self, app, state):
        return bool(app.get('auto') and catalog.can_start(app) and state in GONE and not self.choices.of(app['id'])['stopped'])

    def start_missing(self):
        """One after the other, so the computer is not flooded."""
        with self._lock:
            if self._starting_all:
                raise Busy('It is already starting everything.')
            self._starting_all = True
        wanted = [a['id'] for a in self.view()['apps'] if a['missing']]

        def work():
            try:
                for app_id in wanted:
                    state = ((self._data or {}).get('apps', {}).get(app_id) or {}).get('state')
                    if not self._is_missing(self.apps[app_id], state):
                        continue  # turned off, or already on, since the button was pressed
                    try:
                        self.act(app_id, 'start').join()
                    except Busy:
                        continue
            finally:
                self._starting_all = False
        threading.Thread(target=work, daemon=True).start()
        return wanted

    def choose(self, app_id, field, value):
        possible = {'tidy': bool(self.apps[app_id].get('free')), 'tell': True}.get(field, catalog.can_start(self.apps[app_id]))
        if value and not possible:
            raise Refused('The hub cannot start this app, so it cannot do that.')
        self.choices.set(app_id, **{field: value})
        words = {'autostart': 'start with the hub', 'keep_on': 'be kept on', 'tidy': 'give memory back by itself',
                 'tell': 'send messages to your phone'}[field]
        self.history.add('button', f"{self._label(app_id)} will {'' if value else 'not '}{words}", app_id)

    # plans, pause, logs, and apps that were added on the page

    def plan(self, app_id, action, at, days):
        app = self.apps[app_id]
        if not {'start': catalog.can_start(app), 'stop': catalog.can_stop(app), 'restart': catalog.can_restart(app)}.get(action):
            raise Refused('The hub cannot do that with this app.')
        try:
            self.plans.add(app_id, action, at, days)
        except ValueError as err:
            raise Refused(str(err)) from err

    def drop_plan(self, app_id, plan_id):
        self.plans.remove(app_id, plan_id)

    def pause(self, hours):
        self.plans.pause(hours)
        self.history.add('button', f'The hub on the {self.name} does nothing by itself for {hours} hours' if hours else f'The hub on the {self.name} looks after the apps again')

    def logs(self, app_id):
        return self.link.ask('logs', app=self.apps[app_id])

    def find(self):
        found = self.link.ask('discover', timeout=90, known=list(self.apps.values()), ignore=self._ignore)['found']
        self._found = {c['app']['id']: c['app'] for c in found}
        return [{'id': c['app']['id'], 'name': c['app']['name'], 'about': c['app']['about'], 'why': c['why'], 'command': c['command'],
                 'running': c['running'], 'can_start': catalog.can_start(c['app'])} for c in found]

    def add(self, names, save):
        """Only things this hub found itself can be added, never something the page made up."""
        new = [{**self._found[n], 'id': f'{self.id}-{n}'[:60], 'machine': self.id, 'added': True} for n in names if n in self._found]
        new = [a for a in new if a['id'] not in self.apps]
        self.apps = {**self.apps, **{a['id']: a for a in new}}
        for app in new:
            self.choices.know(app)
            self.history.add('button', f"{self._label(app['id'])} was added to the hub", app['id'])
        save([a for a in self.apps.values() if a.get('added')])
        self._wake.set()
        return [a['id'] for a in new]

    def remove(self, app_id, save):
        if not self.apps[app_id].get('added'):
            raise Refused('This app is part of the list in config/apps.json. Remove it there.')
        self.history.add('button', f'{self._label(app_id)} was removed from the hub. The app itself was not touched')
        self.apps = {k: a for k, a in self.apps.items() if k != app_id}
        save([a for a in self.apps.values() if a.get('added')])
        self._wake.set()

    def set_startup(self, item, enabled):
        self.link.ask('startup_set', item=item, enabled=enabled)
        self.refresh_startup()
        self.history.add('button', f"{item.split('|', 1)[1]} will {'' if enabled else 'not '}start with the {self.name}")

    # what the page shows

    def view(self):
        data, busy, results = self._data or {}, self._busy, self._results
        states = {} if self._error else data.get('apps', {})
        apps = [{**catalog.for_page(a), **self.choices.of(a['id']), 'plans': self.plans.of(a['id']), 'status': states.get(a['id']), 'busy': busy.get(a['id']),
                 'last': results.get(a['id']), 'missing': self._is_missing(a, (states.get(a['id']) or {}).get('state'))}
                for a in self.apps.values()]
        return {'computer': {'id': self.id, 'name': self.name, 'address': self.machine['address'], 'error': self._error,
                             'reachable': None if not self._at and not self._error else not self._error,
                             'at': self._at, 'time': time.time(), 'machine': data.get('machine'),
                             'process_count': data.get('process_count', 0), 'starting_all': self._starting_all,
                             'paused': self.plans.paused, 'full_in': self.days.full_in()},
                'apps': apps}

    def detail(self, what):
        return {'startup': lambda: self._startup, 'programs': lambda: (self._data or {}).get('processes', []),
                'history': self.history.latest, 'trend': self.trend.all, 'memory': self.memory,
                'days': self.days.of_apps}[what]()
