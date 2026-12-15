"""离线发行包。对原始清单字节验签，禁止通过清单指定脚本或任意文件名。"""
import hashlib
import json
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def ensure(condition, msg):
    if not condition:
        raise ValueError(msg)


def sign(bundle, private_key, arch, version, images, model, notices):
    bundle.mkdir(mode=0o700, exist_ok=False)
    archive = bundle / 'images.tar'
    subprocess.run(['docker', 'image', 'save', '-o', archive,
                    *sorted(set(images.values()))], check=True)
    files = {'images.tar': digest(archive)}
    for name, src in [('model.gguf', model), ('notices.txt', notices)]:
        if src:
            target = bundle / name
            shutil.copyfile(src, target)
            files[name] = digest(target)
    record = dict(schema='jianmi-release-v1', arch=arch, version=version, images=images, files=files)
    manifest = bundle / 'manifest.json'
    manifest.write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')
    subprocess.run(['openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', private_key,
                    '-in', manifest, '-out', bundle / 'manifest.sig'], check=True)
    print('已生成签名发行包', bundle)


def verify(bundle, public_key, arch):
    ensure(public_key and public_key.is_file(), '需单独提供受信任的发行验签公钥。')
    ensure(bundle.resolve() not in public_key.resolve().parents, '验签公钥不能来自待验证的发行包。')
    manifest = bundle / 'manifest.json'
    ensure(manifest.stat().st_size < 65536, '发行清单异常。')
    # 锁定用于解释的字节，避免验签后重新读取另一个清单。
    data = manifest.read_bytes()
    with NamedTemporaryFile() as snapshot:
        snapshot.write(data)
        snapshot.flush()
        subprocess.run(['openssl', 'pkeyutl', '-verify', '-pubin', '-rawin', '-inkey', public_key,
                        '-in', snapshot.name, '-sigfile', bundle / 'manifest.sig'], check=True)
    record = json.loads(data)
    ensure(record.get('schema') == 'jianmi-release-v1' and record.get('arch') == arch,
           '清单版本或平台不匹配。')
    images, files = record['images'], record['files']
    required = {'db', 'server', 'web'}
    ensure(required <= set(images) <= required | {'worker', 'llama'}, '镜像清单不完整或包含未知服务。')
    ensure(all(re.fullmatch('sha256:[0-9a-f]{64}', v) for v in images.values()), '镜像 ID 格式错误。')
    ensure({'images.tar'} <= set(files) <= {'images.tar', 'model.gguf', 'notices.txt'}, '制品清单异常。')
    ensure(('llama' in images) == ('model.gguf' in files) and ('llama' not in images or 'worker' in images),
           '模型与运行时不配套。')
    for name, checksum in files.items():
        file = bundle / name
        ensure(not file.is_symlink() and file.is_file() and digest(file) == checksum, f'文件缺失或摘要不符 {name}')
    return record
