"""只操作指定实例，离线快照始终由 restic 加密。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from deploy import compose, engine, exclusive, ready, require, run, settings, start
from release import digest


def restic(args, *cmd, **kw):
    env = {k: v for k, v in os.environ.items() if not k.startswith('RESTIC_')}
    return run('restic', '--no-cache', '--repo', args.repo, '--password-file',
               args.password_file, *cmd, env=env, **kw)


def repository(args, initialize=False):
    require(not args.repo.is_relative_to(args.home) and not args.home.is_relative_to(args.repo),
            '备份仓与实例目录必须分开。')
    key = args.password_file
    require(not key.is_relative_to(args.repo) and not key.is_relative_to(args.home),
            '恢复凭据须放在独立路径。')
    require(key.is_file() and not key.stat().st_mode & 0o077 and key.read_bytes().strip(),
            '恢复口令文件必须非空且仅所有者可读。')
    if initialize and not args.repo.exists():
        restic(args, 'init')
    restic(args, 'cat', 'config', stdout=subprocess.DEVNULL)


def inventory(path):
    result = {}
    for item in path.rglob('*'):
        require(not item.is_symlink(), '快照内不能包含符号链接。')
        if item.is_file() and item != path / 'sha256.json':
            result[item.relative_to(path).as_posix()] = digest(item)
    return result


def pause(c):
    compose(c, 'stop', 'web')
    compose(c, 'stop', 'server')


def snapshot(args, c, stage):
    # 运行凭据、引导码、宿主配置和私钥不进入备份。恢复时生成新的凭据。
    with (stage / 'db.dump').open('xb') as db:
        compose(c, 'exec', '-T', 'db', 'pg_dump', '-Fc', '-U', 'jianmi',
                '-d', 'jianmi', '--no-owner', '--no-privileges', stdout=db)
    shutil.copytree(args.home / 'data', stage / 'data', symlinks=True)
    record = {key: c[key] for key in ('installation', 'images', 'version', 'secure')}
    if 'llama' in c['images']:
        record['model'] = digest(args.home / 'model.gguf')
    record['platform'] = engine()
    (stage / 'version.json').write_text(json.dumps(record))
    (stage / 'sha256.json').write_text(json.dumps(inventory(stage)))
    output = restic(args, '--json', 'backup', '--tag', 'jianmi-v1', '.',
                    cwd=stage, text=True, stdout=subprocess.PIPE).stdout
    summary = json.loads(output.strip().splitlines()[-1])
    require(summary.get('snapshot_id'), '未收到备份完成记录。')
    print('快照 ID', summary['snapshot_id'], flush=True)
    return summary['snapshot_id']


def backup(args):
    repository(args, initialize=True)
    with exclusive(args.home), tempfile.TemporaryDirectory(dir=args.home) as temp:
        c = settings(args.home)
        ready(c)
        try:
            pause(c)
            snapshot(args, c, Path(temp))
        finally:
            start(c)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['backup'])
    parser.add_argument('--home', type=Path, required=True)
    parser.add_argument('--repo', type=Path, required=True)
    parser.add_argument('--password-file', type=Path, required=True)
    args = parser.parse_args()
    for field in ('home', 'repo', 'password_file'):
        setattr(args, field, getattr(args, field).resolve())
    backup(args)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f'未完成  {exc}')
