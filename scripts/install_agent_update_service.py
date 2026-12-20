"""One-time Linux bootstrap: enable the supervisor when the bridge is idle.

Run as the bridge owner, outside its service cgroup, after installing a tested
bridge release. Existing service properties and current state are preserved.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'services/bridge'))
from release_updates import Installation, feed_url, write_json, write


def unit_quote(value):
    if any(c in value for c in '\n\r\0'): raise ValueError('无效的服务路径')
    return '"'+value.replace('\\','\\\\').replace('"','\\"').replace('%','%%')+'"'


def install(program, config, feed, unit, apply=False):
    if sys.platform != 'linux' or os.geteuid() == 0: raise ValueError('请用 Linux 上运行 Agent 的普通账号执行')
    if not re.fullmatch(r'[a-zA-Z0-9_.-]+\.service',unit): raise ValueError('无效的用户服务名称')
    if unit in Path('/proc/self/cgroup').read_text(): raise ValueError('请在设备终端执行，不能在待升级的 Agent 任务内重启自身')
    feed_url(feed)
    program, config = Path(program).resolve(), Path(config).resolve()
    settings=json.loads(config.read_bytes());state_path=Path(settings['state_file'])
    directory=state_path.parent/'updates'
    Installation(program,'bridge',directory).current(verify=True)
    def idle():
        state=json.loads(state_path.read_bytes())
        if any(j.get('status') in ('running','waiting') for j in state['jobs'].values()):
            raise ValueError('首次接入请先等设备任务和队列完成，未修改服务')
    idle()
    supervisor=directory/'supervisor.json'
    definition={'kind':'bridge','program':str(program),'bridge_config':str(config),'directory':str(directory),'feed':feed}
    dropin=Path.home()/'.config/systemd/user'/ (unit+'.d')/'50-workanywhere-updates.conf'
    body=('# Work Anywhere version updates\n[Service]\nExecStart=\nExecStart='+
          ' '.join(unit_quote(x) for x in [sys.executable,'-B',str(program/'release_supervisor.py'),'--config',str(supervisor)])+'\n')
    if not apply: return {'config':definition,'service_dropin':str(dropin),'service_content':body,'applied':False}
    # First-time adoption cannot drain an older process that has no handshake.
    # Require an explicit maintenance stop rather than a racy state-file check.
    active=subprocess.run(['systemctl','--user','is-active',unit],capture_output=True,text=True).stdout.strip()
    if active not in ('inactive','failed'):
        raise ValueError('首次接入需先等任务完成并停止旧服务，未修改配置')
    if dropin.exists() and not dropin.read_text().startswith('# Work Anywhere version updates\n'):
        raise ValueError('已有其他服务配置，未覆盖')
    idle()
    prior=dropin.read_bytes() if dropin.exists() else None
    write_json(supervisor,definition);write(dropin,body.encode())
    try:
        subprocess.run(['systemctl','--user','daemon-reload'],check=True)
        idle()
        subprocess.run(['systemctl','--user','start',unit],check=True)
    except BaseException:
        if prior is None: dropin.unlink(missing_ok=True)
        else: write(dropin,prior)
        subprocess.run(['systemctl','--user','daemon-reload'],check=True)
        raise
    return {'applied':True,'service':unit,'supervisor_config':str(supervisor)}


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--program',type=Path,required=True)
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--feed',required=True)
    parser.add_argument('--unit',default='workanywhere-claude.service')
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    print(json.dumps(install(args.program,args.config,args.feed,args.unit,args.apply),ensure_ascii=False,indent=2))
