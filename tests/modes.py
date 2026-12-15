"""用临时签名包演练三种运行模式。仅替代 Docker、restic 和服务就绪探针。"""
from argparse import Namespace
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import deploy
import maintenance
import release


class Modes(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.key, self.pub = self.root / 'sign.key', self.root / 'release.pem'
        subprocess.run(['openssl', 'genpkey', '-algorithm', 'Ed25519', '-out', self.key], check=True)
        subprocess.run(['openssl', 'pkey', '-in', self.key, '-pubout', '-out', self.pub], check=True)
        self.arch = 'linux/amd64'
        stack.enter_context(patch('deploy.engine', return_value=self.arch))
        stack.enter_context(patch('deploy.identify', side_effect=lambda images, arch: images))
        stack.enter_context(patch('deploy.run', side_effect=self.command))
        stack.enter_context(patch('deploy.probe'))
        stack.enter_context(patch('maintenance.probe'))
        stack.enter_context(patch('deploy.ready', return_value={'initialized': True}))
        stack.enter_context(patch('maintenance.ready'))
        stack.enter_context(patch('maintenance.repository'))
        stack.enter_context(patch('maintenance.restic', side_effect=self.restic))

    def sign(self, version, services):
        folder = self.root / version
        images = {name: 'sha256:' + str(i) * 64 for i, name in enumerate(services)}
        model = self.root / 'test.gguf' if 'llama' in services else None
        if model:
            model.write_text('synthetic-' + version)
        run = subprocess.run

        def command(cmd, **kwargs):
            if cmd[:3] == ['docker', 'image', 'save']:
                Path(cmd[4]).write_bytes(b'archive')
                return
            return run(cmd, **kwargs)

        with patch('release.subprocess.run', command):
            release.sign(folder, self.key, self.arch, version, images, model, None)
        return folder

    def command(self, *cmd, **kwargs):
        if 'pg_dump' in cmd:
            kwargs['stdout'].write(b'synthetic-dump')
        if 'pg_restore' in cmd:
            self.assertEqual(kwargs['stdin'].read(), b'synthetic-dump')
            self.restored += 1
        if cmd[:2] == ('docker', 'compose'):
            env = kwargs['env']
            self.assertEqual(env['COMPOSE_PROFILES'], self.expected)
            self.assertEqual(bool(env['WORKER_URL']), 'worker' in self.expected)
            self.assertEqual(bool(env['LLM_URL']), 'llama' in self.expected)
        return Namespace(stdout=b'{"status":"ok"}')

    def restic(self, args, *cmd, **kwargs):
        if 'backup' in cmd:
            shutil.copytree(kwargs['cwd'], args.repo, dirs_exist_ok=True)
            return Namespace(stdout='{"snapshot_id":"abcdef12"}')
        self.assertEqual(cmd[0], 'restore')
        shutil.copytree(args.repo, cmd[-1], dirs_exist_ok=True)

    def invoke(self, action, home, bundle=None, *flags):
        argv = ['test', action, '--home', str(home), *flags]
        if bundle:
            argv += ['--bundle', str(bundle), '--key', str(self.pub)]
        if action != 'install':
            argv += ['--repo', str(home.parent / 'repo'), '--password-file', str(self.root / 'unused')]
        with patch.object(sys, 'argv', argv):
            (deploy.main if action == 'install' else maintenance.main)()

    def test_modes(self):
        services = ['db', 'server', 'web', 'worker', 'llama']
        original = self.sign('1.0.0', services)
        update = self.sign('1.1.0', services)
        for flags, profiles in [((), 'worker,llama'), (('--ocr-only',), 'worker'), (('--no-worker',), '')]:
            with self.subTest(flags=flags):
                self.expected, self.restored = profiles, 0
                base = self.root / (profiles or 'manual')
                base.mkdir()
                home, target = base / 'old', base / 'new'
                self.invoke('install', home, original, *flags)
                (home / 'data/test.txt').write_text('synthetic')
                self.invoke('backup', home)
                meta = json.loads((base / 'repo/version.json').read_text())
                self.assertEqual('model' in meta, 'llama' in profiles)
                if 'llama' not in profiles:
                    with self.assertRaisesRegex(ValueError, '未启用大模型'):
                        self.invoke('restore', target, None, '--snapshot', 'abcdef12',
                                    '--model', str(original / 'model.gguf'))
                    self.assertFalse(target.exists())
                self.invoke('restore', target, original, '--snapshot', 'abcdef12')
                self.invoke('upgrade', home, update)
                for path, version in [(target, '1.0.0'), (home, '1.1.0')]:
                    state = deploy.settings(path)
                    self.assertEqual(state['version'], version)
                    self.assertEqual(set(state['images']), set(services[:3]) | set(filter(None, profiles.split(','))))
                    self.assertEqual((path / 'data/test.txt').read_text(), 'synthetic')
                    self.assertEqual((path / 'model.gguf').exists(), 'llama' in profiles)
                self.assertEqual(self.restored, 2)

    def test_invalid_combinations(self):
        home = self.root / 'new'
        bundle = self.sign('1.0.0', ['db', 'server', 'web'])
        with patch.object(sys, 'argv', ['test', 'install', '--home', str(home), '--local', '--ocr-only']):
            with self.assertRaisesRegex(ValueError, '仅用于签名包'):
                deploy.main()
        with self.assertRaisesRegex(ValueError, '包含识别服务'):
            self.invoke('install', home, bundle, '--ocr-only')
        with self.assertRaises(SystemExit), patch('sys.stderr'):
            self.invoke('install', home, bundle, '--ocr-only', '--no-worker')
        full = self.sign('1.1.0', ['db', 'server', 'web', 'worker', 'llama'])
        (full / 'model.gguf').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, '摘要'):
            self.invoke('install', home, full, '--ocr-only')
        self.assertFalse(home.exists())

    def test_missing_worker_on_upgrade(self):
        home = self.root / 'old'
        original = self.sign('1.0.0', ['db', 'server', 'web', 'worker'])
        update = self.sign('1.1.0', ['db', 'server', 'web'])
        self.expected = 'worker'
        self.invoke('install', home, original, '--ocr-only')
        before = deploy.settings(home)
        with self.assertRaisesRegex(ValueError, '包含识别服务'):
            self.invoke('upgrade', home, update)
        self.assertEqual(deploy.settings(home), before)


if __name__ == '__main__':
    os.umask(0o077)
    unittest.main()
