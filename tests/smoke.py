"""本机隔离演练。需预先准备 postgres:17、caddy:2.10-alpine、python:3.13-slim。"""
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from deploy import compose, ready, run, settings


def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class Deployment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.version = 'smoke-' + secrets.token_hex(6)
        cls.images = [f'jianmi-{name}:{cls.version}' for name in ['server', 'worker', 'web']]
        run('docker', 'image', 'inspect', 'postgres:17', stdout=subprocess.DEVNULL)
        source = ROOT / 'tests/fixtures'
        run('docker', 'build', '--pull=false', '--network=none', '--build-arg',
            'PYTHON_IMAGE=' + os.getenv('PYTHON_IMAGE', 'python:3.13-slim'),
            '-t', cls.images[0], '-t', cls.images[1], source)
        cls.addClassCleanup(run, 'docker', 'image', 'rm', *cls.images[:2])
        run('docker', 'build', '--pull=false', '--network=none', '-f', source / 'Dockerfile.web',
            '-t', cls.images[2], source)
        cls.addClassCleanup(run, 'docker', 'image', 'rm', cls.images[2])

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='jm-')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.home = self.base / '合成 测试'
        self.addCleanup(self.clean, self.home)
        self.install = ['sh', ROOT / 'scripts/install.sh', '--local', '--home', self.home,
                        '--port', str(port()), '--version', self.version]

    def clean(self, home):
        if (home / 'state.json').exists():
            compose(settings(home), 'down', '-v', '--timeout', '2')

    def test_install(self):
        run(*self.install, '--dry-run')
        self.assertFalse(self.home.exists())
        run(*self.install)
        c = settings(self.home)
        self.assertEqual((self.home / 'bootstrap-token').stat().st_mode & 0o777, 0o600)
        self.assertFalse(ready(c)['initialized'])
        self.assertEqual((self.home / 'data/check.txt').read_text(), 'synthetic')
        self.assertNotEqual(subprocess.run(self.install).returncode, 0)
        result = compose(c, 'exec', '-T', 'db', 'psql', '-U', 'jianmi', '-Atc',
                         'select rolsuper from pg_roles where rolname=current_user',
                         stdout=subprocess.PIPE, text=True)
        self.assertEqual(result.stdout.strip(), 'f')
        records = json.loads(compose(c, 'ps', '--format', 'json', 'web', stdout=subprocess.PIPE).stdout)
        self.assertEqual({x['URL'] for x in records['Publishers'] if x['PublishedPort']}, {'127.0.0.1'})


if __name__ == '__main__':
    unittest.main()
