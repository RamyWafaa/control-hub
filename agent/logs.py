"""The last lines an app wrote down, without the secrets that may be in them."""
import os
import re

from agent.apps import ActionProblem
from agent.redact import redact

LINES, BYTES, WIDEST = 200, 128 * 1024, 400
_ADDRESS = re.compile(r'(?i)\b(https?|wss?)://([^/\s"\'<>]+)/[^\s"\'<>]+')
_LONG = re.compile(r'(?<![\w-])(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{28,}(?![\w-])')
_COLOURS = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')


def clean(line):
    """Web addresses keep only their first part: some of them are as good as a key."""
    line = _ADDRESS.sub(r'\1://\2/...', _COLOURS.sub('', line))
    return redact(_LONG.sub('***', line), WIDEST)


def _tail(path):
    with open(path, 'rb') as file:
        file.seek(0, os.SEEK_END)
        size = file.tell()
        file.seek(max(0, size - BYTES))
        data = file.read()
    text = data.decode('utf-16-le' if data[:200].count(0) > 60 else 'utf-8', 'replace')
    lines = text.splitlines()[1 if size > BYTES else 0:]
    return [clean(x) for x in lines if x.strip()][-LINES:]


def read(app):
    """The newest of the app's log files comes first."""
    if not app.get('logs'):
        raise ActionProblem('The hub does not know where this app writes its log.')
    paths = [p for p in map(os.path.expandvars, app['logs']) if os.path.isfile(p)]
    if not paths:
        raise ActionProblem('It has not written a log yet.')
    found = []
    for path in sorted(paths, key=os.path.getmtime, reverse=True):
        try:
            found.append({'name': os.path.basename(path), 'changed': os.path.getmtime(path), 'lines': _tail(path)})
        except OSError:
            continue  # written to right now, or not readable for this account
    if not found:
        raise ActionProblem('Its log cannot be read right now.')
    return {'files': found}
