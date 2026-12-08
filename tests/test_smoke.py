"""Exercise the deployed command without an external broker or worker."""

import http.client
import os
from pathlib import Path
import shelve
import shlex
import socket
import string
import subprocess
import sys
import tempfile
import time
import unittest

# Register the options used when unpickling persisted Flower event state.
import flower.options


ROOT = Path(__file__).resolve().parents[1]


class ProcfileSmokeTest(unittest.TestCase):
    def test_web_serves_dashboard_and_metrics_and_saves_state(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]

        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'flower.db'
            env = {
                'PATH': str(Path(sys.executable).parent) + os.pathsep + os.defpath,
                'PYTHONUTF8': '1',
                'PYTHONDONTWRITEBYTECODE': '1',
                'PORT': str(port),
                'BROKER_URL': 'memory://',
                'FLOWER_MAX_TASKS': '100',
                'FLOWER_ADDRESS': '127.0.0.1',
                'FLOWER_DB': str(database),
                'BROKER_API': 'http://127.0.0.1:1/api/',
            }
            command = (ROOT / 'Procfile').read_text().strip().removeprefix('web: ')
            argv = shlex.split(string.Template(command).substitute(env))
            with tempfile.TemporaryFile() as logs:
                process = subprocess.Popen(
                    argv, cwd=directory, env=env,
                    stdout=logs, stderr=subprocess.STDOUT,
                )
                try:
                    deadline = time.monotonic() + 15
                    while time.monotonic() < deadline:
                        if process.poll() is not None:
                            logs.seek(0)
                            self.fail(logs.read().decode(errors='replace'))
                        try:
                            status, dashboard = self.fetch(port, '/')
                            break
                        except OSError:
                            time.sleep(0.1)
                    else:
                        self.fail('Flower did not start within 15 seconds')

                    self.assertEqual(status, 200)
                    self.assertIn(b'Flower', dashboard)
                    self.assertIn(b'Worker Name', dashboard)
                    status, metrics = self.fetch(port, '/metrics')
                    self.assertEqual(status, 200)
                    self.assertIn(b'flower_events_total', metrics)
                finally:
                    if process.poll() is None:
                        process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                        self.fail('Flower did not stop within 10 seconds')

                logs.seek(0)
                self.assertIn(b'Broker: memory://', logs.read())

            with shelve.open(str(database), flag='r') as state:
                self.assertEqual(state['events'].max_tasks_in_memory, 100)

    @staticmethod
    def fetch(port, path):
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
        try:
            connection.request('GET', path)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()


if __name__ == '__main__':
    unittest.main()
