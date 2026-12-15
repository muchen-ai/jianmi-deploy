"""不连接 Docker。合成文件只验证签名、模型和平台选择，不能用于生产。"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from deploy import local_images, networks
import release


class OfflineRelease(unittest.TestCase):
    def test_platform(self):
        args = argparse.Namespace(platform='linux/amd64', no_worker=False, model='test', version='1.0.0')
        tags = local_images(args)
        self.assertEqual(tags['db'], 'jianmi-base/postgres:17-amd64')
        self.assertEqual(tags['worker'], 'jianmi-worker:1.0.0-amd64')
        self.assertEqual(tags['llama'], 'jianmi-llama:1.0.0-amd64')
        args.platform = None
        self.assertEqual(local_images(args)['db'], 'postgres:17')
        self.assertEqual(local_images(args)['web'], 'jianmi-web:1.0.0')
        self.assertEqual(networks('10.224.42.0/26')[-1], '10.224.42.48/28')
        with self.assertRaises(ValueError):
            networks('127.0.0.0/26')

    def test_signature_and_payloads(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            signing, trusted = folder / 'sign.key', folder / 'release.pem'
            model, notices = folder / 'toy.gguf', folder / 'notices.txt'
            model.write_bytes(b'synthetic-only')
            notices.write_text('synthetic notices')
            run = subprocess.run
            run(['openssl', 'genpkey', '-algorithm', 'Ed25519', '-out', signing], check=True)
            run(['openssl', 'pkey', '-in', signing, '-pubout', '-out', trusted], check=True)
            bundle = folder / 'bundle'
            images = dict.fromkeys(['db', 'server', 'web', 'worker', 'llama'], 'sha256:' + 'a' * 64)

            def simulate_docker(command, **kw):
                if command[:3] == ['docker', 'image', 'save']:
                    Path(command[4]).write_bytes(b'simulated-archive')
                    return
                return run(command, **kw)

            with patch('release.subprocess.run', simulate_docker):
                release.sign(bundle, signing, 'linux/amd64', '1.0.0', images, model, notices)
            release.verify(bundle, trusted, 'linux/amd64')
            with self.assertRaises(ValueError):
                release.verify(bundle, trusted, 'linux/arm64')
            for filename in ('model.gguf', 'notices.txt', 'images.tar'):
                path = bundle / filename
                data = path.read_bytes()
                path.write_bytes(data + b'!')
                with self.assertRaises(ValueError):
                    release.verify(bundle, trusted, 'linux/amd64')
                path.write_bytes(data)
            (bundle / 'untrusted.pem').write_bytes(trusted.read_bytes())
            with self.assertRaises(ValueError):
                release.verify(bundle, bundle / 'untrusted.pem', 'linux/amd64')


if __name__ == '__main__':
    os.umask(0o077)
    unittest.main()
