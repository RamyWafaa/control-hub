"""The line between the hub and the helper on one computer. Reconnects by itself."""
import json
import os
import subprocess
import threading
import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as TooSlow

NO_WINDOW = 0x08000000
FIRST_PAUSE, LONGEST_PAUSE = 5, 120


class LinkProblem(Exception):
    """The computer or its helper could not be reached."""


class Refused(Exception):
    """The helper was reached and said no, in words meant for the owner."""


class Link:
    def __init__(self, name, command, folder, clock=time.time):
        first = os.path.join(folder, command[0])
        self.name, self._folder, self._clock = name, folder, clock
        self._command = [os.path.normpath(first) if os.path.exists(first) else command[0], *command[1:]]
        self._lock, self._writing, self._waiting = threading.Lock(), threading.Lock(), {}
        self._process, self._next_id, self._pause, self._not_before = None, 0, FIRST_PAUSE, 0

    def _connect(self):
        if self._process and self._process.poll() is None:
            return self._process
        if self._clock() < self._not_before:
            raise LinkProblem(f'{self.name} cannot be reached right now.')
        self._not_before = self._clock() + self._pause
        self._pause = min(self._pause * 2, LONGEST_PAUSE)
        try:
            self._process = subprocess.Popen(
                self._command, cwd=self._folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding='utf-8', errors='replace', creationflags=NO_WINDOW)
        except OSError as err:
            raise LinkProblem(f'The helper for {self.name} did not start: {err.strerror}.') from err
        threading.Thread(target=self._listen, args=(self._process,), daemon=True).start()
        return self._process

    def _listen(self, process):
        for line in process.stdout:
            try:
                reply = json.loads(line)
                with self._lock:
                    owner, future = self._waiting.pop(reply['id'], (None, None))
            except (ValueError, KeyError, TypeError):
                continue
            self._pause, self._not_before = FIRST_PAUSE, 0
            if future:
                future.set_result(reply)
        process.wait()
        with self._lock:
            lost = [k for k, (owner, _) in self._waiting.items() if owner is process]
            futures = [self._waiting.pop(k)[1] for k in lost]
        for future in futures:
            future.set_exception(LinkProblem(f'The connection to {self.name} was lost.'))

    def ask(self, op, timeout=60, **details):
        future = Future()
        with self._lock:
            process = self._connect()
            self._next_id += 1
            number = self._next_id
            self._waiting[number] = (process, future)
        try:
            with self._writing:
                process.stdin.write(json.dumps({'id': number, 'op': op, **details}) + '\n')
                process.stdin.flush()
        except (OSError, ValueError) as err:
            with self._lock:
                self._waiting.pop(number, None)
            raise LinkProblem(f'{self.name} cannot be reached right now.') from err
        try:
            reply = future.result(timeout)
        except TooSlow as err:
            with self._lock:
                self._waiting.pop(number, None)
            raise LinkProblem(f'{self.name} did not answer in time.') from err
        if not reply['ok']:
            raise Refused(reply['error'])
        return reply['data']

    def drop(self):
        """Hang up, so the next question starts with a fresh connection."""
        process = self._process
        if process and process.poll() is None:
            process.kill()

    close = drop
