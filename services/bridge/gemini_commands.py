"""The supported agy command surface; never treat a control command as a prompt.

Native context compaction uses stream-json. CLI reports use a separate --print
invocation, as documented at https://antigravity.google/docs/cli/headless/.
"""
import json
from pathlib import Path
import re
import uuid

COMMANDS = (
    {'name': 'compact', 'title': '压缩上下文',
     'description': '压缩原会话；可附带压缩后继续执行的任务，会使用额度'},
    {'name': 'context', 'title': '查看上下文', 'description': '仅支持设备终端的交互界面', 'disabled': True,
     'reason': '当前 Antigravity CLI 仅在终端交互模式支持 /context，请在设备终端查看'},
    {'name': 'usage', 'title': '查看额度', 'description': '读取当前设备账号的 Gemini 额度'},
)
REPORTS = {'usage'}


def parse(text):
    match = re.fullmatch(r'/([A-Za-z][A-Za-z0-9_.:-]*)(?:\s+([\s\S]*))?', text.strip()) if isinstance(text, str) else None
    return (match[1], (match[2] or '').strip()) if match else None


def validate(text, item, *, attachments=False, forwarded=False):
    command = parse(text)
    if command is None:
        return None
    name, args = command
    row = next((row for row in COMMANDS if row['name'] == name), None)
    if row is None:
        raise ValueError('此 Gemini 指令尚未接入，请输入 / 查看可用指令，或在设备终端执行')
    if row.get('disabled'):
        raise ValueError(row['reason'])
    if attachments or forwarded:
        raise ValueError('Gemini 原生指令请单独发送，不能附带附件或转发内容')
    if name in REPORTS and args:
        raise ValueError('/' + name + ' 不接受附加消息，请单独执行')
    native_id = None
    if name != 'usage':
        native_id = item.get('native_id') or item.get('id')
        try:
            valid = str(uuid.UUID(native_id)) == native_id
        except (ValueError, TypeError, AttributeError):
            valid = False
        if (not valid or not item.get('resumable') or item.get('archived') or item.get('desktop_only')
                or item.get('native_store') == 'desktop'):
            raise ValueError('请在已有对话的 Gemini CLI 会话中执行 /' + name)
    return {'name': name, 'native_id': native_id}


def check_session(control, item, home, store):
    if control['name'] == 'usage':
        return
    current = validate('/' + control['name'], item)
    if current != control or not (Path(home) / '.gemini' / store / 'conversations' / (control['native_id'] + '.db')).is_file():
        raise RuntimeError('原 Gemini 会话已变化或记录缺失，指令未执行；请刷新后重试')


def catalog(item):
    commands = []
    for row in COMMANDS:
        entry = dict(row)
        try:
            validate('/' + row['name'], item)
        except ValueError as error:
            entry.update(disabled=True, reason=str(error))
        commands.append(entry)
    return {'state': 'ready', 'provider': 'gemini', 'commands': commands}


def report(raw):
    """agy versions return a text report or a JSON report, never an event stream."""
    text = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', raw).strip()
    if not text:
        raise RuntimeError('Gemini 指令未返回查询结果，请在设备终端核对')
    try:
        data = json.loads(text)
    except ValueError:
        return {'is_error': False, 'result': text}
    if isinstance(data, dict) and data.get('status') in ('ERROR', 'FAILED'):
        return {'is_error': True, 'error': str(data.get('error') or 'Gemini 查询失败')}
    if isinstance(data, dict) and isinstance(data.get('response'), str):
        text = data['response'].strip()
        if not text:
            raise RuntimeError('Gemini 指令未返回查询结果，请在设备终端核对')
    return {'is_error': False, 'result': text}
