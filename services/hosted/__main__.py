"""Local-only administration of one standalone bridge. Never emit a key in a pipe."""
import argparse
import json
import os
from pathlib import Path
import secrets
import stat
import sys
import tempfile
import time

sys.path.append(str(Path(__file__).parent/'deps'))
from e2ee import decode_key, dependencies

DATA = Path.home()/'.config/workanywhere'


def private(path):
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError('需要本人独占的设备目录')


def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(json.dumps(data).encode())
        temporary = Path(f.name)
    os.replace(temporary, path)


def main():
    import fcntl
    os.umask(0o077)
    parser = argparse.ArgumentParser(description='管理本机 Work Anywhere 端到端加密')
    parser.add_argument('action', choices=['prepare','show','enable','status','rotate'])
    args = parser.parse_args()
    private(DATA)
    config = json.loads((DATA/'config.json').read_text())
    name = config['device_name']
    if name not in ('217','218','130') or Path(config['state_file']).parent != DATA:
        raise ValueError('本安装程序仅适用于 217、218、130 的独立桥接')
    dependencies()
    root = DATA/'e2ee'
    active = os.path.lexists(DATA/'e2ee-required') or os.path.lexists(root/'required')
    if args.action == 'prepare' and not active:
        root.mkdir(mode=0o700, exist_ok=True)
    private(root)
    key_file = root/'device.json'
    with (root/'control.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action == 'prepare' and not key_file.exists():
            if active:
                raise ValueError('已启用设备缺少密钥，请从本机私有备份恢复')
            write(key_file, dict(key=secrets.token_urlsafe(32), epoch=secrets.token_hex(16)))
        record = json.loads(key_file.read_bytes())
        decode_key(record['key'])
        if args.action == 'show':
            if not sys.stdout.isatty():
                raise ValueError('配对密钥只能在自己的交互式终端查看')
            print(f'仅用于设备 {name}。请勿截图、转发或保存终端日志。')
            try:
                import qrcode
            except ImportError:
                pass
            else:
                qr = qrcode.QRCode(border=4)
                qr.add_data(record['key'])
                qr.print_ascii(invert=True)
            print('配对密钥  ' + record['key'])
            return
        if args.action == 'rotate':
            if not active:
                raise ValueError('设备尚未启用')
            write(key_file, dict(key=secrets.token_urlsafe(32), epoch=secrets.token_hex(16)))
            print('旧密钥已失效。用 show 查看新密钥并重新配对。')
        if args.action == 'enable' and not active:
            proof = root/('verified-'+record['epoch'])
            if not proof.is_file() or not 0 <= time.time()-proof.stat().st_mtime <= 600:
                raise ValueError('请先在主站加密工作台验证本机配对密钥，验证后 10 分钟内启用')
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                raise ValueError('请在本机终端确认切换')
            print('请确认任务已结束并关闭旧工作台。切换会停用明文接口、实时共享和带正文的推送。可在加密工作台另行开启通用提醒。')
            if input('输入本机设备名确认启用  ').strip() != name:
                raise ValueError('已取消')
            if not 0 <= time.time()-proof.stat().st_mtime <= 600:
                raise ValueError('验证已过期，请重新验证后再启用')
            write(DATA/'e2ee-required', dict(version=1))
            write(root/'required', dict(version=1))
            active = True
        print(name, '已要求端到端加密' if active else '密钥已准备，尚未启用端到端加密')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        sys.exit(str(error) if type(error) is ValueError else '请检查本机安装、密钥和目录权限')
