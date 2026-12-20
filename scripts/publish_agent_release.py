"""Publish reviewed artifacts locally; copy packages first, switch feeds last."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'services/bridge'))
from release_updates import digest, manifest, package, write, file_lock


def publish(source, destination, rollout=None):
    source, destination = Path(source), Path(destination)
    prepared = []
    for kind in ('bridge','connect','personal'):
        path = source/kind/'stable.json'
        if not path.exists(): continue
        raw = path.read_bytes()
        info = json.loads(raw)
        manifest(raw, kind, 'linux', info)
        payload = (path.parent/info['artifact']).read_bytes()
        if len(payload) != info['size'] or digest(payload) != info['sha256']:
            raise ValueError('安装包校验失败')
        package(payload, kind, info)
        if rollout is not None:
            if type(rollout) is not int or not 0 <= rollout <= 100: raise ValueError('无效的发布比例')
            info['rollout'] = rollout
        prepared.append((kind, info, payload))
    if not prepared: raise ValueError('没有可发布的稳定版本')
    created = not destination.exists()
    destination.mkdir(parents=True, exist_ok=True, mode=0o755)
    if created: destination.chmod(0o755)
    with file_lock(destination/'.publish.lock'):
        for kind, info, payload in prepared:
            folder = destination/kind
            old = folder/'stable.json'
            if old.exists():
                previous = json.loads(old.read_bytes())
                if info['sequence'] < previous['sequence'] or (info['sequence']==previous['sequence'] and info['sha256']!=previous['sha256']):
                    raise ValueError('不能降低发布序号或替换同一版本的程序')
            target = folder/info['artifact']
            if target.exists() and digest(target.read_bytes()) != info['sha256']:
                raise ValueError('不可覆盖已有安装包')
        for kind, info, payload in prepared:
            target = destination/kind/info['artifact']
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            target.parent.chmod(0o755)  # public code artifacts, including under a private shell umask
            if not target.exists(): write(target, payload, 0o644)
        for kind, info, payload in prepared:
            write(destination/kind/'stable.json', json.dumps(info, ensure_ascii=False, indent=2).encode(), 0o644)
    return [kind for kind, _, _ in prepared]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--rollout', type=int)
    args = parser.parse_args()
    print(json.dumps({'published':publish(args.source,args.destination,args.rollout)}))
