"""Try the real buttons on this computer with a throwaway app. Run by hand: python tests/live_check.py

It makes a small Windows task of its own, presses every button on it, and removes it again.
"""
import os
import platform
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from hub.__main__ import USUAL  # noqa: E402
from hub.link import Link  # noqa: E402

NAME, PORT = 'HubTryout', 8851
APP = {'id': 'test', 'match': [{'cmd': 'ControlHubTestApp'}], 'ports': [PORT], 'health': f'http://127.0.0.1:{PORT}/',
       'start': {'kind': 'task', 'task': NAME}, 'stop': {'kind': 'end'}, 'tasks': [NAME], 'keepalive': [NAME], 'wait': 30}
ARGUMENTS = ('-c "import http.server as h; h.SimpleHTTPRequestHandler.log_message = lambda *a: None; '
             f"h.HTTPServer(('127.0.0.1', {PORT}), h.SimpleHTTPRequestHandler).serve_forever() #ControlHubTestApp\"")
MAKE = f"""
import sys, os, getpass, win32com.client
s = win32com.client.Dispatch('Schedule.Service'); s.Connect(); f = s.GetFolder('\\\\')
if sys.argv[1] == 'remove': f.DeleteTask('{NAME}', 0); sys.exit()
t = s.NewTask(0); a = t.Actions.Create(0); a.Path = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
a.Arguments = {ARGUMENTS!r}; a.WorkingDirectory = os.path.dirname(sys.executable)
g = t.Triggers.Create(9); g.UserId = getpass.getuser(); f.RegisterTaskDefinition('{NAME}', t, 6, None, None, 3)
"""


def run_here(action):
    """Run the little script above through the hub's own Python."""
    subprocess.run([sys.executable, '-', action], input=MAKE, text=True, check=True, timeout=40)


def main():
    machine = platform.node()
    link = Link(machine, USUAL['helper'], ROOT)
    state = lambda: link.ask('snapshot', apps=[APP])['apps']['test']
    item = lambda: next(i for i in link.ask('startup_list')['items'] if i['id'] == f'task|{NAME}')
    run_here('make')
    try:
        assert state()['state'] == 'off'
        print(machine, 'start:', link.ask('start', app=APP)['message'], state()['state'])
        assert state()['state'] == 'running'
        print(machine, 'stop:', link.ask('stop', app=APP)['message'], state())
        assert state()['state'] == 'off' and state()['held_off']
        print(machine, 'start again:', link.ask('start', app=APP)['message'])
        assert state()['state'] == 'running' and not state()['held_off'] and item()['enabled']
        link.ask('startup_set', item=f'task|{NAME}', enabled=False)
        assert not item()['enabled']
        link.ask('stop', app=APP)
        print(machine, 'all buttons work')
    finally:
        try:
            link.ask('stop', app=APP)
        except Exception as err:
            print(machine, 'could not tidy up the test app:', err)
        run_here('remove')
        link.close()


if __name__ == '__main__':
    main()
