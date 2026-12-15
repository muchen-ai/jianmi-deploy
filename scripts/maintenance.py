"""只操作指定实例，离线快照始终由 restic 加密。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import re
import secrets
import subprocess
import sys
import tempfile

from deploy import (artifacts, compose, create, exclusive, platform_for, load_images, networks,
                    probe, ready, require, run, save, settings, start)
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
    record['platform'] = c['platform']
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


def unpack(args, stage):
    require(re.fullmatch('[a-f0-9]{8,64}', args.snapshot or ''), '恢复需要指定准确的快照 ID。')
    restic(args, 'restore', args.snapshot, '--verify', '--target', stage)
    require(inventory(stage) == json.loads((stage / 'sha256.json').read_text()),
            '文件摘要核对失败，请检查备份完整性。')
    return json.loads((stage / 'version.json').read_text())


def migrate(c, db):
    # 只在新建的独立卷内还原，先禁用 Web 请求，再由服务执行数据库版本迁移及旧会话清理。
    compose(c, 'up', '--wait', '--pull', 'never', '--no-build', 'db')
    with db.open('rb') as stream:
        compose(c, 'exec', '-T', 'db', 'pg_restore', '-U', 'jianmi', '-d', 'jianmi',
                '--no-owner', '--no-privileges', '--single-transaction', stdin=stream)
    compose(c, 'up', '-d', '--pull', 'never', '--no-build', 'server', reset=True)
    probe_cmd = ('for i in $(seq 1 90); do '
                 'wget -q -T 2 -O - http://server:8080/api/v1/health && exit 0; '
                 'sleep 1; done; exit 1')
    response = compose(c, 'run', '--rm', '-T', '--no-deps',
                       '--entrypoint', 'sh', 'web', '-c', probe_cmd, stdout=subprocess.PIPE)
    require(json.loads(response.stdout)['status'] == 'ok', '迁移后服务尚未就绪。')
    # 清除一次性维护开关。下次重启不应再次吊销新会话。
    compose(c, 'stop', 'server')
    compose(c, 'up', '-d', '--pull', 'never', '--no-build', 'server')


def populate(args, c, stage):
    marker = args.home / '.restoring'
    marker.touch(exist_ok=False)
    target = args.home / 'data'
    shutil.copytree(stage / 'data', target, dirs_exist_ok=True)
    if os.getuid() == 0:
        for path in [target, *target.rglob('*')]:
            os.chown(path, 10001, 10001)
    migrate(c, stage / 'db.dump')
    marker.unlink()


def keep_services(args, images):
    # 实例和快照只记录实际启用的服务，签名包可能还包含未启用的模型或识别镜像。
    args.no_worker = 'worker' not in images
    args.ocr_only = not args.no_worker and 'llama' not in images


def restore(args):
    require(not args.home.exists() and args.home.parent.is_dir(), '恢复仅接受已有父目录下的新目录。')
    repository(args)
    probe(args.port)
    arch = args.arch = platform_for(args)
    args.networks = networks(args.subnet)
    with tempfile.TemporaryDirectory(dir=args.home.parent) as tmp:
        stage = Path(tmp)
        meta = unpack(args, stage)
        require(meta['platform'] == arch, '恢复须使用同架构的原版发行物。')
        keep_services(args, meta['images'])
        args.secure = meta['secure']
        args.version = meta['version']
        if args.bundle:
            images = artifacts(args, arch)
            require(images == meta['images'] and args.version == meta['version'], '请提供备份对应的原版发行物。')
        else:
            require(not args.key, '使用发行验签公钥时请提供 --bundle。')
            images = meta['images']
        if 'llama' in images:
            require(args.model and digest(args.model) == meta['model'], '恢复需要相同的本地模型。')
        else:
            require(not args.model, '原实例未启用大模型，恢复时不能指定 --model。')
        load_images(args, arch, images)
        c = create(args, images)
        with exclusive(args.home):
            populate(args, c, stage)
            start(c)
    print('新实例已建立。请重新登录，核对离职与撤权记录并重新验证安装授权。')


def upgrade(args):
    home = args.home
    require(args.bundle and args.key, '升级仅支持经签名的发行包。')
    require(not args.bundle.resolve().is_relative_to(home), '升级包放在实例目录以外。')
    repository(args, initialize=True)
    with exclusive(home), tempfile.TemporaryDirectory(dir=home.parent) as tmp:
        old = settings(home)
        ready(old)
        stage = Path(tmp)
        keep_services(args, old['images'])
        args.port, args.secure, args.networks = old['port'], old['secure'], old['networks']
        arch = args.arch = platform_for(args)
        require(arch == old['platform'], '不能通过升级切换容器架构。')
        images = artifacts(args, arch)
        require(set(images) == set(old['images']), '升级不能隐式增减本地服务。')
        require(args.version != old['version'], '不能用同版包重装已有实例。')
        if all(re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', v) for v in (args.version, old['version'])):
            require(list(map(int, args.version.split('.'))) > list(map(int, old['version'].split('.'))),
                    '不能通过升级命令降级。')
        load_images(args, arch, images)
        run_id = secrets.token_hex(5)
        previous = home.with_name(home.name + '.previous-' + run_id)
        failed = home.with_name(home.name + '.failed-' + run_id)
        try:
            pause(old)
            snapshot_id = snapshot(args, old, stage)
            require(inventory(stage) == json.loads((stage / 'sha256.json').read_text()),
                    '备份摘要校验失败。')
            compose(old, 'down')  # 保留旧数据库卷，释放网络和端口。
            home.rename(previous)
        except BaseException:
            start(old)
            raise
        candidate = None
        try:
            candidate = create(args, images)
            candidate['installation'] = old['installation']
            save(home, candidate)
            with exclusive(home):
                populate(args, candidate, stage)
        except BaseException:
            # 候选环境尚未发布 Web。从未改动旧数据库和原件，可安全切回。
            if candidate:
                compose(candidate, 'down')
            if home.exists():
                home.rename(failed)
            previous.rename(home)
            start(old)
            print('候选迁移失败，已恢复原实例。隔离现场', failed, file=sys.stderr)
            raise
        print('旧实例目录', previous, '备份', snapshot_id, flush=True)
        # 自此可能接收新写入，任何错误均交由管理员评估，禁止自动覆盖新数据。
        start(candidate)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['backup', 'restore', 'upgrade'])
    parser.add_argument('--snapshot')
    parser.add_argument('--port', type=int, default=4880)
    parser.add_argument('--platform', choices=['linux/amd64', 'linux/arm64'])
    parser.add_argument('--subnet')
    parser.add_argument('--model', type=Path)
    parser.add_argument('--bundle', type=Path)
    parser.add_argument('--key', type=Path)
    parser.set_defaults(local=False, license_key=None)
    parser.add_argument('--home', type=Path, required=True)
    parser.add_argument('--repo', type=Path, required=True)
    parser.add_argument('--password-file', type=Path, required=True)
    args = parser.parse_args()
    for field in ('home', 'repo', 'password_file'):
        setattr(args, field, getattr(args, field).resolve())
    if args.action == 'backup':
        backup(args)
    elif args.action == 'upgrade':
        upgrade(args)
    else:
        restore(args)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f'未完成  {exc}')
