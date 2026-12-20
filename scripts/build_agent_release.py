"""Build an explicit stable release, independent of ordinary Git pushes."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import zipfile

import build_installer as base


def bridge_archive():
    files = dict(base.bridge_modules())
    files['release.json'] = json.dumps(base.release_metadata('bridge', files), sort_keys=True).encode()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as archive:
        for name, data in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(name), data, compress_type=zipfile.ZIP_DEFLATED)
    return stream.getvalue()


def build(output, *, rollout=10, notes='', kinds=('bridge','connect','personal')):
    if type(rollout) is not int or not 0 <= rollout <= 100 or len(notes) > 4000:
        raise ValueError('无效的发布比例或更新说明')
    source = subprocess.check_output(['git','-C',str(base.ROOT),'rev-parse','HEAD'], text=True).strip()
    for kind in kinds:
        if kind == 'bridge':
            payload = bridge_archive()
        elif kind == 'connect':
            from build_connect import dependencies
            payload = base.archive(dependencies())
        elif kind == 'personal':
            payload = base.archive()
        else: raise ValueError('未知的安装类型')
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            info = json.loads(archive.read('release.json'))
        checksum = hashlib.sha256(payload).hexdigest()
        suffix = '.zip' if kind == 'bridge' else '.pyz'
        name = 'v'+info['version']+'-'+checksum[:12]+suffix
        folder = Path(output)/kind
        folder.mkdir(parents=True, exist_ok=True)
        (folder/name).write_bytes(payload)
        manifest = {k:v for k,v in info.items() if k != 'files'}
        manifest.update(artifact=name, sha256=checksum, size=len(payload), rollout=rollout, notes=notes,
                        source_commit=source, platforms=['linux'] if kind=='bridge' else
                        ['linux','darwin','win32'] if kind=='connect' else ['linux'])
        (folder/'stable.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rollout', type=int, default=10, help='默认先向 10%% 设备开放')
    parser.add_argument('--notes-file', type=Path, required=True)
    args = parser.parse_args()
    if subprocess.check_output(['git','-C',str(base.ROOT),'status','--porcelain']).strip():
        parser.error('先提交并验证代码，再构建正式版本；不会发布工作区中的未提交修改')
    print(build(args.output, rollout=args.rollout, notes=args.notes_file.read_text()))
