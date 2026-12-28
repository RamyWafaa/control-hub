# Your own list of apps

You do not need any file here. The hub finds apps by itself and keeps them in `data/apps.json`.

If you want more control, put these two files here. They are ignored by git, so they stay private.

## settings.json

```json
{
  "port": 8850,
  "ignore": "a pattern for things the hub should never list",
  "machines": [
    {"id": "desk", "name": "Desk PC", "computer": "DESKTOP-ABC", "address": "https://desktop-abc.your-tailnet.ts.net:8850"},
    {"id": "attic", "name": "Attic server", "computer": "ATTIC", "address": "https://attic.your-tailnet.ts.net:8850"}
  ]
}
```

With `machines` you name the computers yourself. `computer` is the Windows name. Use the same two files on every computer.

## apps.json

```json
{"apps": [{
  "id": "comfyui", "machine": "desk", "group": "AI", "name": "ComfyUI",
  "about": "Makes pictures and videos.",
  "match": [{"cmd": "ComfyUI[\\\\/]main\\.py"}],
  "ports": [8188],
  "health": "http://127.0.0.1:8188/",
  "url": "http://127.0.0.1:8188",
  "start": {"kind": "task", "task": "ComfyUI"},
  "stop": {"kind": "end"},
  "auto": true,
  "free": {"port": 8188},
  "needs": {"memory": 20},
  "logs": ["%LOCALAPPDATA%\\ComfyUI\\comfyui.log"]
}]}
```

| Field | Meaning |
|---|---|
| `match` | How to recognise its programs: `name` and `cmd` are patterns, `cwd` is the folder it runs in. "Off" ends everything that matches, so be exact. |
| `ports`, `health` | It counts as on when these ports are open and the address answers. |
| `start` | `task` (a Windows task), `open` (a file, as if you double-clicked it) or `script` (a `.ps1` file). |
| `stop` | `end`, `close` (asks its window to close), `task` (ends only what that Windows task started), `script` or `command`. |
| `tasks`, `keepalive` | Windows tasks to end with it, and tasks that would bring it back. |
| `periodic` | For a job that only runs on a timer: the name of its Windows task. |
| `auto` | It should always be on, so the page tells you when it is not. |
| `autostart`, `keep_on` | What the switches in Settings show before you change them. |
| `free` | The port of a ComfyUI that may put its models away when it is idle. |
| `needs` | Memory in GB it needs. It does not start by itself when there is less. |
| `logs` | Its log files. |
| `away` | An address for its page that works from your other devices. |
| `warn_start`, `warn_stop` | What to say before you press the button. |
