"""Messages to the owner's phone, through the phone maker's own message service. The text is encrypted on the way."""
import base64
import hashlib
import json
import logging
import queue
import threading
import time
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pywebpush import WebPushException, webpush

from hub import files

KINDS = {'app': 'An app stops or has a problem', 'computer': 'A computer goes away or comes back',
         'room': 'Memory, a drive or the graphics card needs care'}
# Only the message services of the big browsers. The hub never sends anything to another address.
SERVICES = ('web.push.apple.com', 'fcm.googleapis.com', 'updates.push.services.mozilla.com', '.notify.windows.com')
CONTACT = 'mailto:control-hub@example.com'
KEEP_TRYING = 6 * 3600
log = logging.getLogger('hub')


class BadDevice(Exception):
    pass


def _plain(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def make_keys():
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return {'private': _plain(key.private_numbers().private_value.to_bytes(32, 'big')), 'public': _plain(public)}


def load_keys(path):
    keys = files.read(path, {})
    if not keys.get('private'):
        keys = make_keys()
        files.write(path, keys)
    return keys


def _is_service(address):
    parts = urlsplit(address)
    host = parts.hostname or ''
    return parts.scheme == 'https' and parts.port in (None, 443) and any(host == s or (s[0] == '.' and host.endswith(s)) for s in SERVICES)


def _push(device, message):
    webpush(device['subscription'], json.dumps(message), vapid_private_key=device['key'], vapid_claims={'sub': CONTACT},
            ttl=KEEP_TRYING, timeout=15, headers={'Urgency': 'high'})


def check_device(body, keys, old=None):
    """Turn what the page sent into what is kept. Only known fields, only sensible values."""
    try:
        zone, quiet, summary = body['zone'], body['quiet'], body['summary']
        ZoneInfo(zone)
        hours = [summary, *(quiet or [])]
        good = (isinstance(body['name'], str) and 0 < len(body['name']) <= 40 and (quiet is None or len(quiet) == 2)
                and all(h is None or (type(h) is int and 0 <= h <= 23) for h in hours) and set(body['kinds']) <= set(KINDS))
        if not good:
            raise ValueError
        found = {'name': body['name'], 'zone': zone, 'quiet': quiet, 'summary': summary, 'kinds': sorted(body['kinds'])}
        if old:
            return {**old, **found}
        sent = body['subscription']
        subscription = {'endpoint': sent['endpoint'], 'keys': {k: sent['keys'][k] for k in ('p256dh', 'auth')}}
        if not _is_service(subscription['endpoint']) or not all(isinstance(v, str) and len(v) < 200 for v in subscription['keys'].values()):
            raise ValueError
        return {**found, 'subscription': subscription, 'key': keys['private']}
    except (KeyError, TypeError, ValueError, OSError, AttributeError) as err:
        raise BadDevice('This device cannot get messages.') from err


def is_device(data):
    """A device that another hub sent: complete, and with an address of a real message service."""
    try:
        check_device(data, {'private': data['key']})
    except (BadDevice, KeyError):
        return False
    return isinstance(data['key'], str) and len(data['key']) < 100


def device_id(subscription):
    return hashlib.sha256(subscription['endpoint'].encode()).hexdigest()[:20]


def is_quiet(device, now):
    if not device['quiet']:
        return False
    begin, end = device['quiet']
    hour = datetime.fromtimestamp(now, ZoneInfo(device['zone'])).hour
    return begin <= hour < end if begin <= end else hour >= begin or hour < end


class Notifier:
    def __init__(self, shared, keys, send=_push, clock=time.time):
        self.keys, self._shared, self._send, self._clock = keys, shared, send, clock
        self._held, self._told, self._line = {}, {}, queue.Queue(200)

    def run(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                self.deliver(*self._line.get())
            except Exception:
                log.exception('A message could not be sent')

    def devices(self):
        """For the page: without the parts that would let somebody send to it."""
        return {k: {f: v for f, v in d.items() if f not in ('subscription', 'key')} for k, d in self._shared.all('device').items()}

    def save(self, body):
        old = self._shared.all('device').get(body['id']) if isinstance(body.get('id'), str) else None
        device = check_device(body, self.keys, old)
        name = device_id(device['subscription'])
        self._shared.put('device', name, device)
        return {'id': name}

    def forget(self, name):
        if name not in self._shared.all('device'):
            raise BadDevice('This device is not on the list.')
        self._shared.put('device', name, None)

    def tell(self, kind, title, text, page='apps'):
        for name, device in self._shared.all('device').items():
            if kind not in device['kinds']:
                continue
            if is_quiet(device, self._clock()):
                self._held = {**self._held, name: (*self._held.get(name, ()), title)[-30:]}
            else:
                self.send(name, title, text, page)

    def send(self, name, title, text, page='apps'):
        try:
            self._line.put_nowait((name, {'title': title[:90], 'text': text[:240], 'page': page}))
        except queue.Full:
            log.warning('Too many messages are waiting, so one was dropped')

    def deliver(self, name, message):
        """True when it was handed over. A phone that removed the app is forgotten."""
        device = self._shared.all('device').get(name)
        if not device:
            return False
        try:
            self._send(device, message)
            return True
        except WebPushException as err:
            code = getattr(err.response, 'status_code', None)
            log.warning('The message service answered %s', code)
            if code in (404, 410):
                self._shared.put('device', name, None)
        except OSError as err:
            log.warning('The message service could not be reached: %s', type(err).__name__)
        return False

    def tick(self, summary):
        """Once in a while: what waited during the quiet hours, and the daily summary."""
        now = self._clock()
        for name, device in self._shared.all('device').items():
            held = self._held.get(name)
            if held and not is_quiet(device, now):
                self._held = {k: v for k, v in self._held.items() if k != name}
                self.send(name, held[0] if len(held) == 1 else f'{len(held)} things during your quiet hours', '. '.join(held), 'activity')
            local = datetime.fromtimestamp(now, ZoneInfo(device['zone']))
            if device['summary'] == local.hour and local.minute < 15 and self._told.get(name) != local.date():
                self._told = {**self._told, name: local.date()}
                if device.get('key') == self.keys['private']:  # only the hub the phone belongs to sends it
                    self.send(name, *summary())
