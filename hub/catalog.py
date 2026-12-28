"""The list of apps, read from config/apps.json and checked before anything uses it."""
import json
import re

KINDS_START = {'task': 'task', 'open': 'path', 'script': 'path'}
KINDS_STOP = {'end': None, 'close': None, 'task': 'task', 'script': 'path', 'command': 'command'}
FOR_PAGE = ('id', 'machine', 'group', 'name', 'about', 'auto', 'url', 'away', 'ports', 'warn_start', 'warn_stop', 'needs')


class CatalogProblem(Exception):
    pass


def load(path):
    with open(path, encoding='utf-8') as file:
        return json.load(file)


def _check(app, machines):
    problems = []
    if not re.fullmatch(r'[a-z0-9-]+', app.get('id', '')):
        problems.append('its id may only use small letters, numbers and dashes')
    problems += [f'"{k}" is missing' for k in ('name', 'about', 'group') if not app.get(k)]
    if app.get('machine') not in machines:
        problems.append('its computer is unknown')
    if not (app.get('match') or app.get('ports') or app.get('periodic')):
        problems.append('nothing says how to recognise it')
    for field, kinds in (('start', KINDS_START), ('stop', KINDS_STOP)):
        how = app.get(field)
        if how and (how.get('kind') not in kinds or (kinds[how['kind']] and not how.get(kinds[how['kind']]))):
            problems.append(f'"{field}" is not filled in correctly')
    if app.get('free') and not (isinstance(app['free'].get('port'), int) and app.get('match')):
        problems.append('"free" is not filled in correctly')
    if app.get('needs') and not isinstance(app['needs'].get('memory'), (int, float)):
        problems.append('"needs" is not filled in correctly')
    if app.get('logs') is not None and not (isinstance(app['logs'], list) and all(isinstance(p, str) for p in app['logs'])):
        problems.append('"logs" is not a list of files')
    for rule in (app.get('match') or []) + (app.get('also_end') or []):
        for key in ('cmd', 'name'):
            try:
                re.compile(rule.get(key) or '')
            except re.error:
                problems.append(f'its {key} pattern is broken')
    return [f'{app.get("id") or "An app"}: {p}' for p in problems]


def load_apps(path, machines):
    return check_apps(load(path)['apps'], machines)


def check_apps(apps, machines):
    problems = [p for a in apps for p in _check(a, machines)]
    if len({a.get('id') for a in apps}) != len(apps):
        problems.append('Two apps have the same id')
    if problems:
        raise CatalogProblem('; '.join(problems))
    return apps


def can_start(app):
    return bool(app.get('start') or app.get('periodic'))


def can_stop(app):
    return bool(app.get('stop') or app.get('periodic'))


def can_restart(app):
    return can_start(app) and can_stop(app) and not app.get('periodic')


def for_page(app):
    return {**{k: app[k] for k in FOR_PAGE if app.get(k) is not None},
            'can_start': can_start(app), 'can_stop': can_stop(app), 'periodic': bool(app.get('periodic')),
            'can_free': bool(app.get('free')), 'has_logs': bool(app.get('logs')), 'added': bool(app.get('added')), 'keeps_off': bool(app.get('keepalive') or app.get('periodic'))}
