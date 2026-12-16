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
        platform = os.getenv('JIANMI_TEST_PLATFORM')
        cls.target = ['--platform', platform] if platform else []
        suffix = '-' + platform.split('/')[1] if platform else ''
        cls.images = [f'jianmi-{name}:{cls.version}{suffix}' for name in ['server', 'worker', 'web']]
        db = 'jianmi-base/postgres:17' + suffix if suffix else 'postgres:17'
        caddy = 'jianmi-base/caddy:2.10' + suffix if suffix else 'caddy:2.10-alpine'
        run('docker', 'image', 'inspect', db, stdout=subprocess.DEVNULL)
        source = ROOT / 'tests/fixtures'
        run('docker', 'build', *cls.target, '--pull=false', '--network=none', '--build-arg',
            'PYTHON_IMAGE=' + os.getenv('PYTHON_IMAGE', 'python:3.13-slim'),
            '-t', cls.images[0], '-t', cls.images[1], source)
        cls.addClassCleanup(run, 'docker', 'image', 'rm', *cls.images[:2])
        run('docker', 'build', *cls.target, '--pull=false', '--network=none', '-f', source / 'Dockerfile.web',
            '--build-arg', 'CADDY_IMAGE=' + caddy, '-t', cls.images[2], source)
        cls.addClassCleanup(run, 'docker', 'image', 'rm', cls.images[2])

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='jm-')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.home = self.base / '合成 测试'
        self.addCleanup(self.clean, self.home)
        self.install = ['sh', ROOT / 'scripts/install.sh', '--local', '--home', self.home,
                        '--port', str(port()), '--version', self.version, *self.target]

    def clean(self, home):
        if (home / 'state.json').exists():
            compose(settings(home), 'down', '-v', '--timeout', '2')

    def test_signed_release(self):
        private, public = self.base / 'signing.key', self.base / 'release.pem'
        bundle = self.base / 'offline'
        run('openssl', 'genpkey', '-algorithm', 'Ed25519', '-out', private)
        run('openssl', 'pkey', '-in', private, '-pubout', '-out', public)
        run('sh', ROOT / 'scripts/package.sh', '--out', bundle, '--signing-key', private,
            '--no-worker', '--version', self.version, *self.target)
        install = ['sh', ROOT / 'scripts/install.sh', '--home', self.home, '--bundle', bundle,
                   '--port', str(port()), '--key', public, *self.target]
        signature = bundle / 'manifest.sig'
        original = signature.read_bytes()
        signature.write_bytes(b'0' * len(original))
        self.assertNotEqual(subprocess.run(install).returncode, 0)
        signature.write_bytes(original)
        self.assertFalse(self.home.exists())
        run(*install, '--dry-run')
        self.assertFalse(self.home.exists())
        run(*install)
        self.assertNotIn('worker', settings(self.home)['images'])
        with (bundle / 'images.tar').open('ab') as archive:
            archive.write(b'altered')
        self.assertNotEqual(subprocess.run([*install, '--home', self.base / 'reject',
                                            '--port', str(port())]).returncode, 0)
        self.assertFalse((self.base / 'reject').exists())

    def backup(self):
        self.password = self.base / 'password'
        self.password.write_text(secrets.token_hex(32))
        self.password.chmod(0o600)
        self.repo = self.base / 'repository'
        self.credentials = ['--repo', self.repo, '--password-file', self.password]
        out = run('sh', ROOT / 'scripts/backup.sh', '--home', self.home,
                  *self.credentials, stdout=subprocess.PIPE, text=True).stdout
        return next(line.split()[-1] for line in out.splitlines() if line.startswith('快照 ID '))

    def test_backup(self):
        run(*self.install, '--no-worker')
        snapshot = self.backup()
        self.assertEqual(ready(settings(self.home))['status'], 'ok')
        output = run('restic', *self.credentials, 'ls', snapshot, text=True,
                     stdout=subprocess.PIPE).stdout
        self.assertIn('/db.dump', output)
        self.assertIn('/data/check.txt', output)
        self.assertNotIn('bootstrap-token', output)
        self.assertNotIn('state.json', output)
        self.assertIn('/sha256.json', output)

    def test_restore(self):
        run(*self.install, '--no-worker')
        old = settings(self.home)
        compose(old, 'exec', '-T', 'db', 'psql', '-U', 'jianmi', '-v', 'ON_ERROR_STOP=1',
                '-c', 'create table trial (amount integer); insert into trial values (860)')
        (self.home / 'data/example.txt').write_text('synthetic-proof')
        snapshot = self.backup()
        target = self.base / 'restore'
        self.addCleanup(self.clean, target)
        run('sh', ROOT / 'scripts/restore.sh', '--home', target, '--snapshot', snapshot,
            '--port', str(port()), *self.target, *self.credentials)
        new = settings(target)
        self.assertNotEqual(old['installation'], new['installation'])
        self.assertNotEqual(old['app_password'], new['app_password'])
        self.assertEqual((target / 'data/example.txt').read_text(), 'synthetic-proof')
        self.assertEqual((target / 'data/reset.txt').read_text(), 'yes')
        result = compose(new, 'exec', '-T', 'db', 'psql', '-U', 'jianmi', '-Atc',
                         'select sum(amount) from trial', stdout=subprocess.PIPE, text=True)
        self.assertEqual(result.stdout.strip(), '860')
        self.assertEqual(ready(new)['status'], 'ok')

    def test_upgrade(self):
        run(*self.install, '--no-worker')
        old = settings(self.home)
        key, pub = self.base / 'sign.key', self.base / 'pub.pem'
        run('openssl', 'genpkey', '-algorithm', 'Ed25519', '-out', key)
        run('openssl', 'pkey', '-in', key, '-pubout', '-out', pub)
        for image in self.images[::2]:
            next_image = image.replace(self.version, self.version + '-next')
            run('docker', 'image', 'tag', image, next_image)
            self.addCleanup(run, 'docker', 'image', 'rm', next_image)
        bundle = self.base / 'update'
        run('sh', ROOT / 'scripts/package.sh', '--no-worker', '--version', self.version + '-next',
            '--signing-key', key, '--out', bundle, *self.target)
        password = self.base / 'recovery.key'
        password.write_text(secrets.token_hex(32))
        password.chmod(0o600)
        upgrade = ['sh', ROOT / 'scripts/upgrade.sh', '--bundle', bundle, '--key', pub, '--home',
                   self.home, '--repo', self.base / 'backup', '--password-file', password, *self.target]
        flag = self.home / 'data/fail'
        flag.touch()
        self.assertNotEqual(subprocess.run(upgrade).returncode, 0)
        self.assertEqual(settings(self.home)['project'], old['project'])
        self.assertEqual(ready(old)['status'], 'ok')
        flag.unlink()
        self.addCleanup(self.old_volumes)
        run(*upgrade)
        new = settings(self.home)
        self.assertEqual(new['installation'], old['installation'])
        self.assertEqual(new['version'], self.version + '-next')
        self.assertNotEqual(new['project'], old['project'])
        self.assertEqual(ready(new)['status'], 'ok')

    def old_volumes(self):
        for archive in self.base.glob('*.*/state.json'):
            state = json.loads(archive.read_text())
            run('docker', 'volume', 'rm', state['project'] + '_pg')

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

    def test_model_connection(self):
        # 仅渲染 Compose，不启动模型或业务服务，也不依赖额外的推理镜像。
        self.home.mkdir()
        (self.home / 'compose.yaml').write_bytes((ROOT / 'docker/compose.yaml').read_bytes())
        (self.home / 'bootstrap-token').write_text('synthetic')
        images = dict(db='postgres:17', server=self.images[0], web=self.images[2])
        config = dict(home=str(self.home), project='jmprobe', images=images, secure=False, port=4880,
                      networks=[f'10.232.{i}.0/28' for i in range(4)], installation='synthetic',
                      platform='linux/amd64', admin_password='synthetic', app_password='synthetic')
        for mode in ['manual', 'worker', 'llama']:
            with self.subTest(mode=mode):
                if mode != 'manual':
                    images[mode] = self.images[1]
                result = compose(config, 'config', '--format', 'json', stdout=subprocess.PIPE)
                services = json.loads(result.stdout)['services']
                for name in ['server', 'worker'] if mode != 'manual' else ['server']:
                    env = services[name]['environment']
                    self.assertEqual(env['JIANMI_LLM_URL'], 'http://llama:8080/v1' if mode == 'llama' else '')
                    self.assertEqual(env['JIANMI_LLM_MODEL'], 'Qwen3')


if __name__ == '__main__':
    unittest.main()
