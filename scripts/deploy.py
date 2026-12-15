"""简秘主机管理。只使用本机 Docker、标准库和明确选择的交付物。"""
import argparse
import contextlib
import fcntl
import json
import ipaddress
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import uuid

import release

ROOT = Path(__file__).resolve().parents[1]
DOCKER = ROOT / 'docker'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def read(*args):
    return run(*args, stdout=subprocess.PIPE, text=True).stdout.strip()


def engine():
    endpoint = os.environ.get('DOCKER_HOST') or read(
        'docker', 'context', 'inspect', '--format', '{{.Endpoints.docker.Host}}')
    require(endpoint.startswith('unix://'), '仅支持本地 Unix 套接字上的 Docker。')
    run('docker', 'compose', 'version', stdout=subprocess.DEVNULL)
    arch = read('docker', 'version', '--format', '{{.Server.Os}}/{{.Server.Arch}}')
    require(arch in ('linux/arm64', 'linux/amd64'), '仅支持 Linux amd64 和 arm64 容器。')
    return arch


def platform_for(args):
    native = engine()
    return args.platform or native


def local_images(args):
    tags = {'db': 'postgres:17', 'server': 'jianmi-server', 'web': 'jianmi-web'}
    if not args.no_worker:
        tags['worker'] = 'jianmi-worker'
    if args.model:
        tags['llama'] = 'jianmi-llama'
    suffix = ''
    if args.platform:
        suffix = '-' + args.platform.split('/')[1]
        tags['db'] = 'jianmi-base/postgres:17' + suffix
    return {n: ref if ':' in ref else ref + ':' + args.version + suffix for n, ref in tags.items()}


def identify(tags, arch):
    result = {}
    for name, tag in tags.items():
        image = json.loads(read('docker', 'image', 'inspect', tag))[0]
        require(image['Os'] + '/' + image['Architecture'] == arch, f'镜像平台不匹配 {tag}')
        result[name] = image['Id']
    return result


def probe(port):
    require(1024 <= port <= 65535, '入口端口应在 1024 至 65535。')
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(('127.0.0.1', port))


@contextlib.contextmanager
def exclusive(home):
    with (home / '.lock').open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError('该实例已有维护任务。') from exc
        yield


def save(home, config):
    temporary = home / '.state.new'
    temporary.write_text(json.dumps(config, indent=2) + '\n')
    temporary.replace(home / 'state.json')


def settings(home):
    c = json.loads((home / 'state.json').read_text())
    require(c['home'] == str(home), '实例目录发生变化，请通过恢复命令迁移。')
    if 'platform' not in c:
        c['platform'] = engine()
    return c


def compose(c, *args, reset=False, **kw):
    home = Path(c['home'])
    profiles = [p for p in ('worker', 'llama') if p in c['images']]
    env = {k: v for k, v in os.environ.items() if not k.startswith('COMPOSE_')}
    env.update({k.upper() + '_IMAGE': v for k, v in c['images'].items()})
    env.update({f'NET_{i}': subnet for i, subnet in enumerate(c['networks'])})
    env.update(TARGET_PLATFORM=c['platform'])
    env.update(DB_ADMIN_PASSWORD=c['admin_password'], APP_PASSWORD=c['app_password'],
               BOOTSTRAP_TOKEN=(home / 'bootstrap-token').read_text().strip(),
               PORT=str(c['port']), INSTANCE_ID=c['installation'], SECURE_COOKIE=str(c['secure']).lower(),
               RUNTIME_UID=str(os.getuid() or 10001), RUNTIME_GID=str(os.getgid() or 10001),
               RESET_SESSIONS=str(reset).lower(), COMPOSE_PROFILES=','.join(profiles),
               WORKER_URL='http://worker:8090' if 'worker' in profiles else '',
               LLM_URL='http://llama:8080/v1' if 'llama' in profiles else '')
    return run('docker', 'compose', '--env-file', '/dev/null', '-p', c['project'],
               '-f', str(home / 'compose.yaml'), *args, cwd=home, env=env, **kw)


def url(c):
    return f"http://127.0.0.1:{c['port']}"


def ready(c):
    # 对本机入口做同源检查，避免把请求发给系统代理。
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with client.open(url(c) + '/api/v1/health', timeout=3) as response:
        data = json.load(response)
        require(data.get('status') == 'ok', '业务服务未就绪。')
        return data


def start(c):
    require(not (Path(c['home']) / '.restoring').exists(), '上次迁移未完成。请隔离该实例并重新恢复。')
    compose(c, 'up', '-d', '--pull', 'never', '--no-build')
    for _ in range(90):
        try:
            status = ready(c)
            print('本机入口', url(c))
            if not status.get('initialized'):
                print('首位管理员引导码保存在', Path(c['home']) / 'bootstrap-token')
            return
        except (OSError, ValueError):
            time.sleep(1)
    raise ValueError('业务就绪检查超时。检查本实例的容器状态及迁移日志。')


def networks(subnet):
    block = ipaddress.ip_network(subnet or f'10.{200 + secrets.randbelow(48)}.{secrets.randbelow(256)}.0/26')
    require(block.version == 4 and block.prefixlen == 26 and any(
        block.subnet_of(ipaddress.ip_network(n)) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')),
        '请分配与内网和既有容器网络不冲突的私有 IPv4 /26 网段。')
    return [str(n) for n in block.subnets(new_prefix=28)]


def create(args, images):
    home = args.home
    home.mkdir(mode=0o700, parents=True, exist_ok=False)
    data = home / 'data'
    data.mkdir()
    (data / 'trust').mkdir()
    if args.license_key:
        shutil.copyfile(args.license_key, data / 'trust/platform.pem')
    if os.getuid() == 0:
        os.chown(data, 10001, 10001)
        os.chown(data / 'trust', 10001, 10001)
        if args.license_key:
            os.chown(data / 'trust/platform.pem', 10001, 10001)
    if args.model:
        shutil.copyfile(args.model, home / 'model.gguf')
        (home / 'model.gguf').chmod(0o644)
    for name in ('compose.yaml', 'init.sql.sh'):
        shutil.copyfile(DOCKER / name, home / name)
    (home / 'init.sql.sh').chmod(0o755)
    (home / 'bootstrap-token').write_text(secrets.token_hex(32) + '\n')
    c = dict(home=str(home), project='jm' + secrets.token_hex(7), installation=str(uuid.uuid4()),
             platform=args.arch, port=args.port, networks=args.networks, secure=args.secure, version=args.version, images=images,
             admin_password=secrets.token_hex(32), app_password=secrets.token_hex(32))
    save(home, c)
    return c


def package(args):
    require(not (args.no_worker and args.model), '模型包需配套识别镜像。')
    arch = args.arch = platform_for(args)
    release.sign(args.out, args.signing_key, arch, args.version,
                 identify(local_images(args), arch), args.model, args.notices)


def artifacts(args, arch):
    if args.local:
        require(not args.key, '--key 仅用于签名包。')
        return identify(local_images(args), arch)
    require(not args.model, '发行包只加载签名清单中指定的模型。')
    record = release.verify(args.bundle, args.key, arch)
    images = record['images']
    if args.ocr_only:
        require('worker' in images, '--ocr-only 需要包含识别服务的签名包。')
    if args.no_worker:
        images.pop('worker', None)
    if args.no_worker or args.ocr_only:
        images.pop('llama', None)
    if 'llama' in images:
        args.model = args.bundle / 'model.gguf'
    args.version = record['version']
    return images


def load_images(args, arch, images):
    if args.bundle:
        run('docker', 'image', 'load', '--input', args.bundle / 'images.tar')
    require(identify(images, arch) == images, '镜像与已验证清单不匹配。')


def install(args):
    require(not args.home.exists() and args.home.parent.is_dir(), '请选择已有父目录下的新实例目录。')
    require(not args.ocr_only or args.bundle, '--ocr-only 仅用于签名包。本机安装不指定 --model 即可。')
    require(not (args.no_worker and args.model), '本地模型需同时启用识别服务。')
    arch = args.arch = platform_for(args)
    images = artifacts(args, arch)
    for field in (args.model, args.license_key):
        if field:
            require(field.is_file() and field.stat().st_size, '交付文件不存在或为空。')
    if args.model:
        require(shutil.disk_usage(args.home.parent).free > args.model.stat().st_size, '模型卷空间不足。')
    args.networks = networks(args.subnet)
    probe(args.port)
    run('sh', ROOT / 'skills/jianmi-install/scripts/preflight.sh', args.home.parent)
    if args.dry_run:
        print('制品与端口预检通过。未创建实例。')
        return
    load_images(args, arch, images)
    c = create(args, images)
    with exclusive(args.home):
        compose(c, 'config', '--quiet')
        start(c)


def manage(args):
    c = settings(args.home)
    with exclusive(args.home):
        if args.action == 'start':
            start(c)
        elif args.action == 'stop':
            compose(c, 'stop')
        else:
            compose(c, 'ps')


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    pkg = sub.add_parser('package')
    pkg.set_defaults(handler=package)
    pkg.add_argument('--signing-key', type=Path, required=True)
    pkg.add_argument('--out', type=Path, required=True)
    pkg.add_argument('--platform', choices=['linux/amd64', 'linux/arm64'])
    pkg.add_argument('--version', default='1.0.0')
    pkg.add_argument('--model', type=Path)
    pkg.add_argument('--notices', type=Path)
    pkg.add_argument('--no-worker', action='store_true')
    new = sub.add_parser('install')
    new.set_defaults(handler=install)
    source = new.add_mutually_exclusive_group(required=True)
    source.add_argument('--local', action='store_true', help='仅使用已构建的本机镜像')
    source.add_argument('--bundle', type=Path)
    new.add_argument('--key', type=Path, help='发行验签公钥')
    new.add_argument('--platform', choices=['linux/amd64', 'linux/arm64'])
    new.add_argument('--version', default='1.0.0')
    new.add_argument('--home', type=Path, required=True)
    new.add_argument('--subnet', help='分配给本实例的私有 IPv4 /26 网段')
    new.add_argument('--port', type=int, default=4880)
    new.add_argument('--secure', action='store_true', help='由企业 HTTPS 网关接入')
    mode = new.add_mutually_exclusive_group()
    mode.add_argument('--no-worker', action='store_true', help='关闭本地识别和大模型')
    mode.add_argument('--ocr-only', action='store_true', help='从签名包启用 OCR 与规则，关闭大模型')
    new.add_argument('--model', type=Path)
    new.add_argument('--license-key', type=Path, help='许可验签公钥')
    new.add_argument('--dry-run', action='store_true')
    admin = sub.add_parser('manage')
    admin.set_defaults(handler=manage)
    admin.add_argument('--home', type=Path, required=True)
    admin.add_argument('action', choices=['status', 'start', 'stop'])
    args = parser.parse_args()
    if hasattr(args, 'home'):
        args.home = args.home.resolve()
    args.handler(args)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f'未完成  {exc}')
