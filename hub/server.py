"""The web page and its buttons: for this computer, and for the owner's own devices on Tailscale."""
import gzip
import json
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from hub.link import LinkProblem, Refused
from hub.monitor import Busy
from hub.notify import KINDS, BadDevice

SCRIPT, STYLE = 'text/javascript; charset=utf-8', 'text/css; charset=utf-8'
FILES = {'/': ('index.html', 'text/html; charset=utf-8'), '/style.css': ('style.css', STYLE), '/sheet.css': ('sheet.css', STYLE),
         **{f'/{n}.js': (f'{n}.js', SCRIPT) for n in ('app', 'kit', 'apps', 'pages', 'memory', 'detail', 'more', 'phone', 'worker')},
         '/manifest.webmanifest': ('manifest.webmanifest', 'application/manifest+json'),
         '/icon-180.png': ('icon-180.png', 'image/png'), '/icon-512.png': ('icon-512.png', 'image/png')}
LONGEST_BODY = 64 * 1024
WORTH_PACKING = 1500
POLICY = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
FORWARDED = ('X-Forwarded-For', 'X-Forwarded-Host', 'Tailscale-User-Login')
DETAILS = ('startup', 'programs', 'history', 'trend', 'memory', 'days')
LONGEST_PAUSE = 24 * 30
log = logging.getLogger('hub')


class BadRequest(Exception):
    pass


def _text(body, key):
    value = body.get(key)
    if not isinstance(value, str) or not 0 < len(value) <= 400:
        raise BadRequest(f'"{key}" is missing.')
    return value


def _yes_or_no(body, key):
    if not isinstance(body.get(key), bool):
        raise BadRequest(f'"{key}" is missing.')
    return body[key]


def _side(house, body):
    side = house.side_of(_text(body, 'app'))
    if not side:
        raise BadRequest('Unknown app.')
    return side


def _action(house, body):
    side, action = _side(house, body), _text(body, 'action')
    if action not in ('start', 'stop', 'restart'):
        raise BadRequest('Unknown button.')
    side.act(body['app'], action)
    return {}


def _choice(house, body):
    side, field = _side(house, body), _text(body, 'field')
    if field not in ('autostart', 'keep_on', 'tidy', 'tell'):
        raise BadRequest('Unknown setting.')
    side.choose(body['app'], field, _yes_or_no(body, 'value'))
    return {}


def _startup(house, body):
    machine, item, enabled = _text(body, 'machine'), _text(body, 'item'), _yes_or_no(body, 'enabled')
    if machine not in house.sides or '|' not in item:
        raise BadRequest('Unknown startup item.')
    house.sides[machine].set_startup(item, enabled)
    return {}


def _free(house, body):
    machine, what = _text(body, 'machine'), _text(body, 'what')
    if machine not in house.sides or (what != 'leftovers' and what not in house.sides[machine].apps):
        raise BadRequest('Unknown app.')
    return house.sides[machine].free(what)


def _machine(house, body):
    machine = _text(body, 'machine')
    if machine not in house.sides:
        raise BadRequest('Unknown computer.')
    return house.sides[machine]


def _names(body, key):
    value = body.get(key)
    if not isinstance(value, list) or not 0 < len(value) <= 100 or not all(isinstance(v, str) and len(v) <= 100 for v in value):
        raise BadRequest(f'"{key}" is missing.')
    return value


def _plan(house, body):
    _side(house, body).plan(body['app'], _text(body, 'action'), _text(body, 'time'), body.get('days'))
    return {}


def _drop_plan(house, body):
    _side(house, body).drop_plan(body['app'], _text(body, 'id'))
    return {}


def _pause(house, body):
    side, hours = _machine(house, body), body.get('hours')
    if type(hours) is not int or not 0 <= hours <= LONGEST_PAUSE:
        raise BadRequest('"hours" is missing.')
    side.pause(hours)
    return {}


def _find(house, body):
    side = _machine(house, body)
    return side.find()


def _add(house, body):
    side, names = _machine(house, body), _names(body, 'apps')
    return house.add(names) if side is house.own else side.add(names)


def _remove(house, body):
    side = _side(house, body)
    if side is house.own:
        house.remove(body['app'])
    else:
        side.remove(body['app'])
    return {}


def _set(house, body):
    house.save_set(_text(body, 'name')[:40], _names(body, 'apps'), _text(body, 'id') if body.get('id') else None)
    return {}


def _run_set(house, body):
    if _text(body, 'action') not in ('start', 'stop'):
        raise BadRequest('Unknown button.')
    house.run_set(_text(body, 'id'), body['action'])
    return {}


def _remove_set(house, body):
    house.remove_set(_text(body, 'id'))
    return {}


def _forget_device(house, body):
    house.notifier.forget(_text(body, 'id'))
    return {}


def _try_device(house, body):
    if _text(body, 'id') not in house.notifier.devices():
        raise BadRequest('This device is not on the list.')
    sent = house.notifier.deliver(body['id'], {'title': 'Messages work', 'text': 'The hub can reach this device.', 'page': 'settings'})
    return {'sent': sent}


def _share(house, body):
    try:
        return {'new': house.shared.merge(body.get('records'))}
    except ValueError as err:
        raise BadRequest(str(err)) from err


def _family(house):
    if not house.family:
        raise Refused('Your computers are listed in config/settings.json.')
    return house.family


def _hello(house):
    return {'id': house.own.id, 'name': house.own.name}


def _meet(house, body):
    _family(house).meet(house, _text(body, 'address'))
    return {}


def _messages(house):
    return {'key': house.notifier.keys['public'], 'devices': house.notifier.devices(), 'kinds': KINDS, 'can_search': bool(house.family)}


def _local(house, watched):
    if watched:
        house.own.watched()
    return house.own.view()


GET = {'/api/overview': lambda h, w: h.overview(), '/api/local': _local, '/api/messages': lambda h, w: _messages(h),
       '/api/local/hello': lambda h, w: _hello(h),
       **{f'/api/{d}': (lambda h, w, d=d: h.detail(d)) for d in DETAILS},
       **{f'/api/local/{d}': (lambda h, w, d=d: h.own.detail(d)) for d in DETAILS}}
POST = {'/api/action': _action, '/api/choice': _choice, '/api/startup': _startup, '/api/free': _free,
        '/api/plan': _plan, '/api/plan/remove': _drop_plan, '/api/pause': _pause, '/api/logs': lambda h, body: _side(h, body).logs(body['app']),
        '/api/find': _find, '/api/add': _add, '/api/remove': _remove,
        '/api/set': _set, '/api/set/run': _run_set, '/api/set/remove': _remove_set,
        '/api/device': lambda h, body: h.notifier.save(body), '/api/device/remove': _forget_device, '/api/device/try': _try_device,
        '/api/search': lambda h, body: {'found': _family(h).search(h)}, '/api/local/share': _share, '/api/local/meet': _meet,
        '/api/start-missing': lambda h, body: {'apps': h.start_missing()},
        '/api/local/start-missing': lambda h, body: h.own.start_missing()}


class _Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows, reuse would let two hubs share the port
    daemon_threads = True


class Door:
    """Who may come in.

    On this computer: only the hub's own page. From elsewhere: only through Tailscale, which tells us who is
    asking (and removes that name if somebody tries to write it themselves), and only the owner.
    """

    def __init__(self, port, address, owner):
        self._here = {f'127.0.0.1:{port}', f'localhost:{port}'}
        self._away, self._owner = urlsplit(address).netloc, owner

    def lets_in(self, headers):
        host, origin = headers.get('Host'), headers.get('Origin')
        if any(headers.get(h) is not None for h in FORWARDED):
            if not self._owner or headers.get('Tailscale-User-Login') != self._owner or host != self._away:
                return False
            return origin is None or origin == f'https://{host}'
        return host in self._here and (origin is None or origin == f'http://{host}')


def make_server(house, web, port, owner=None):
    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version, timeout = 'ControlHub', '', 90

        def _send(self, code, content, kind='application/json; charset=utf-8'):
            packed = len(content) > WORTH_PACKING and 'gzip' in (self.headers.get('Accept-Encoding') or '') and not kind.startswith('image')
            content = gzip.compress(content, 5) if packed else content
            self.send_response(code)
            if packed:
                self.send_header('Content-Encoding', 'gzip')
            for name, value in (('Content-Type', kind), ('Content-Length', str(len(content))),
                                ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff'),
                                ('Referrer-Policy', 'no-referrer'), ('Content-Security-Policy', POLICY)):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(content)

        def _reply(self, code, data=None, error=None):
            self._send(code, json.dumps({'ok': error is None, 'data': data, 'error': error}).encode())

        def _welcome(self):
            return Door(self.server.server_port, house.own.machine['address'], owner).lets_in(self.headers)

        def do_GET(self):
            path = urlsplit(self.path).path
            if not self._welcome():
                self._reply(403, error='Not allowed.')
            elif path in GET:
                self._run(lambda: GET[path](house, self.headers.get('X-Watched') == '1'))
            elif path in FILES:
                name, kind = FILES[path]
                with open(os.path.join(web, name), 'rb') as file:
                    self._send(200, file.read(), kind)
            else:
                self._reply(404, error='Not found.')

        def do_POST(self):
            if not self._welcome() or self.headers.get('X-Control-Hub') != '1':
                self._reply(403, error='Not allowed.')
            elif self.path not in POST:
                self._reply(404, error='Not found.')
            else:
                self._run(lambda: POST[self.path](house, self._body()))

        def _body(self):
            try:
                size = int(self.headers.get('Content-Length') or 0)
                if not 0 <= size <= LONGEST_BODY:
                    raise BadRequest('The request is too long.')
                body = json.loads(self.rfile.read(size) or b'{}')
            except ValueError as err:
                raise BadRequest('The request could not be read.') from err
            if not isinstance(body, dict):
                raise BadRequest('The request could not be read.')
            return body

        def _run(self, work):
            try:
                self._reply(200, work())
            except (BadRequest, BadDevice) as err:
                self._reply(400, error=str(err))
            except (Busy, Refused) as err:
                self._reply(409, error=str(err))
            except LinkProblem as err:
                self._reply(503, error=str(err))
            except ConnectionError:
                pass  # the page was closed meanwhile
            except Exception:
                log.exception('Request %s failed', self.path)
                self._reply(500, error='Something went wrong inside the hub. The details are in its log.')

        def log_message(self, *args):
            pass

    return _Server(('127.0.0.1', port), Handler)
