"""What every computer should know: the phones that get messages, and the owner's sets of apps.

Each hub keeps its own copy and gives it to the others. When two copies differ, the latest change wins.
"""
import re
import threading
import time

from hub import files
from hub.notify import is_device

MOST, FORGET_AFTER = 200, 60 * 86400
NAME = re.compile(r'^(device|set)/[\w-]{1,64}$')


def _is_set(data):
    apps = data.get('apps')
    return (isinstance(data.get('name'), str) and 0 < len(data['name']) <= 40 and isinstance(apps, list) and len(apps) <= 100
            and all(isinstance(a, str) and len(a) <= 100 for a in apps))


CHECKS = {'device': is_device, 'set': _is_set}


def _is_good(key, record):
    """Another hub may be older, newer or broken, so what it sends is checked like everything else."""
    return (isinstance(key, str) and NAME.match(key) and isinstance(record, dict)
            and isinstance(record.get('changed'), (int, float)) and (record.get('data') is None or (isinstance(record['data'], dict) and CHECKS[key.split('/')[0]](record['data']))))


class Shared:
    def __init__(self, path, clock=time.time):
        self._path, self._clock, self._lock = path, clock, threading.Lock()
        self._records = {k: r for k, r in files.read(path, {}).items() if _is_good(k, r)}

    def put(self, kind, name, data):
        """Save it here. `None` means removed; that is remembered too, so another copy does not bring it back."""
        key = f'{kind}/{name}'
        with self._lock:
            old = self._records.get(key, {'changed': 0})
            # Always later than the copy it replaces, even if the clocks of the computers differ.
            self._save({**self._records, key: {'changed': max(self._clock(), old['changed'] + 0.001), 'data': data}})

    def merge(self, records):
        if not isinstance(records, dict) or len(records) > MOST:
            raise ValueError('This is not a list of shared things.')
        with self._lock:
            newer = {k: {'changed': r['changed'], 'data': r['data']} for k, r in records.items()
                     if _is_good(k, r) and not self._is_old(r) and r['changed'] > self._records.get(k, {'changed': 0})['changed']}
            if newer:
                self._save({**self._records, **newer})
        return len(newer)

    def _is_old(self, record):
        """Something removed long ago need not be remembered for ever."""
        return record['data'] is None and record['changed'] < self._clock() - FORGET_AFTER

    def _save(self, records):
        records = {k: r for k, r in records.items() if not self._is_old(r)}
        files.write(self._path, records)
        self._records = records

    def everything(self):
        return self._records

    def all(self, kind):
        return {k.split('/', 1)[1]: r['data'] for k, r in self._records.items() if k.startswith(kind + '/') and r['data'] is not None}
