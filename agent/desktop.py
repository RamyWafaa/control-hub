"""Opens and closes windows for the hub.

The hub starts before anybody signs in, so it has no desktop of its own. The Windows task
ControlHubDesktop runs this file on the signed-in desktop instead: `open:<app>` or `close:<app>`,
or `lock:` for the screen.
"""
import ctypes
import json
import os
import subprocess
import sys

from agent import procs

NO_WINDOW = 0x08000000
TASK = 'ControlHubDesktop'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def full_path(path):
    return os.path.normpath(os.path.expandvars(path))


def open_app(app):
    # Explorer opens it exactly as a double click would, so the app does not hang on the hub.
    subprocess.Popen(['explorer.exe', full_path(app['start']['path'])])


def close_app(app):
    """Ask a normal window to close, like pressing its X, so nothing unsaved is lost."""
    for p in procs.find(app.get('match'), procs.list_processes()):
        subprocess.run(['taskkill', '/PID', str(p['pid'])], capture_output=True, creationflags=NO_WINDOW)


def lock_screen():
    if not ctypes.windll.user32.LockWorkStation():
        raise OSError('Windows did not lock the screen.')


def _apps():
    """The owner's list, and the apps that were added on the page."""
    for folder in ('config', 'data'):
        try:
            with open(os.path.join(ROOT, folder, 'apps.json'), encoding='utf-8') as file:
                yield from json.load(file)['apps']
        except FileNotFoundError:
            continue


def main(request):
    if request == 'lock:':
        return lock_screen()
    action, _, app_id = request.partition(':')
    app = next((a for a in _apps() if a['id'] == app_id), None)
    if app and action == 'open' and (app.get('start') or {}).get('kind') == 'open':
        open_app(app)
    elif app and action == 'close' and (app.get('stop') or {}).get('kind') == 'close':
        close_app(app)
    else:
        sys.exit(2)
