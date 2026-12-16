"""Account-owned sidebar metadata. Opaque project keys never confer access."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import uuid

MAX_SECTIONS = 100
MAX_PROJECTS = 2000


class SectionConflict(Exception):
    def __init__(self, current):
        self.current = current


def valid_key(value):
    return (isinstance(value, str) and 0 < len(value) <= 512
            and value == value.strip() and value.isprintable())


def valid_name(value):
    return (isinstance(value, str) and 0 < len(value) <= 80
            and value == value.strip() and value.isprintable())


def validate_state(value):
    if (not isinstance(value, dict) or set(value) != {'revision', 'sections', 'projects', 'open_projects'}
            or type(value['revision']) is not int or value['revision'] < 0
            or not isinstance(value['sections'], list) or len(value['sections']) > MAX_SECTIONS
            or not isinstance(value['projects'], dict) or len(value['projects']) > MAX_PROJECTS
            or not isinstance(value['open_projects'], list) or len(value['open_projects']) > MAX_PROJECTS):
        raise ValueError('Invalid sidebar state')
    ids, names = set(), set()
    for section in value['sections']:
        if (not isinstance(section, dict) or set(section) != {'id', 'name', 'collapsed'}
                or not isinstance(section['id'], str) or len(section['id']) != 32
                or any(c not in '0123456789abcdef' for c in section['id'])
                or not valid_name(section['name']) or type(section['collapsed']) is not bool
                or section['id'] in ids or section['name'].casefold() in names):
            raise ValueError('Invalid sidebar section')
        ids.add(section['id'])
        names.add(section['name'].casefold())
    if (any(not valid_key(k) or v not in ids for k, v in value['projects'].items())
            or any(not valid_key(k) for k in value['open_projects'])
            or len(set(value['open_projects'])) != len(value['open_projects'])):
        raise ValueError('Invalid sidebar project metadata')
    return value


class SectionStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.lock = threading.Lock()

    def path(self, user):
        return self.directory / (hashlib.sha256(user.encode()).hexdigest() + '.json')

    def get(self, user):
        try:
            raw = self.path(user).read_bytes()
        except FileNotFoundError:
            return {'revision': 0, 'sections': [], 'projects': {}, 'open_projects': []}
        try:
            if len(raw) > 4 * 1024 * 1024:
                raise ValueError('Sidebar state too large')
            return validate_state(json.loads(raw))
        except (ValueError, TypeError, KeyError, UnicodeError) as error:
            # Corrupt saved state must never be silently replaced by an empty sidebar.
            raise OSError('Saved sidebar unavailable') from error

    def update(self, user, revision, operation):
        if type(revision) is not int or revision < 0 or not isinstance(operation, dict):
            raise ValueError('Invalid sidebar operation')
        with self.lock:
            current = self.get(user)
            if revision != current['revision']:
                raise SectionConflict(current)
            value = copy.deepcopy(current)
            action = operation.get('action')
            fields = {
                'create': {'action', 'name'}, 'rename': {'action', 'section', 'name'},
                'delete': {'action', 'section'}, 'move': {'action', 'project', 'section'},
                'collapse': {'action', 'section', 'collapsed'},
                'project_open': {'action', 'project', 'open'},
            }
            if action not in fields or set(operation) != fields[action]:
                raise ValueError('Invalid sidebar operation')
            section = next((s for s in value['sections'] if s['id'] == operation.get('section')), None)
            if action in ('create', 'rename'):
                name = operation['name']
                if not valid_name(name):
                    raise ValueError('分区名称须为1至80个可见字符')
                if any(s['name'].casefold() == name.casefold() and s is not section for s in value['sections']):
                    raise ValueError('已有同名分区')
            if action in ('rename', 'delete', 'collapse') and section is None:
                raise ValueError('分区已不存在，请刷新后重试')
            if action == 'create':
                if len(value['sections']) >= MAX_SECTIONS:
                    raise ValueError('分区数量已达上限')
                value['sections'].append({'id': uuid.uuid4().hex, 'name': name, 'collapsed': False})
            elif action == 'rename':
                section['name'] = name
            elif action == 'delete':
                value['sections'].remove(section)
                value['projects'] = {k: v for k, v in value['projects'].items() if v != section['id']}
            elif action == 'collapse':
                if type(operation['collapsed']) is not bool:
                    raise ValueError('Invalid collapse value')
                section['collapsed'] = operation['collapsed']
            elif action in ('move', 'project_open'):
                key = operation['project']
                if not valid_key(key):
                    raise ValueError('Invalid project key')
                if action == 'move':
                    if operation['section'] is not None and section is None:
                        raise ValueError('分区已不存在，请刷新后重试')
                    if section is None:
                        value['projects'].pop(key, None)
                    else:
                        value['projects'][key] = section['id']
                else:
                    if type(operation['open']) is not bool:
                        raise ValueError('Invalid project open value')
                    if operation['open'] and key not in value['open_projects']:
                        value['open_projects'].append(key)
                    elif not operation['open']:
                        value['open_projects'] = [k for k in value['open_projects'] if k != key]
            validate_state(value)
            if value == current:
                return current
            value['revision'] += 1
            self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, temporary = tempfile.mkstemp(dir=self.directory, suffix='.tmp')
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                    json.dump(value, stream, ensure_ascii=False)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, self.path(user))
            except BaseException:
                Path(temporary).unlink(missing_ok=True)
                raise
            return value


class SectionMixin:
    def sections_request(self, path, post=False):
        if path != '/api/sidebar':
            return False
        user = self.workspace()[0]  # allow_request authenticated this identity.
        try:
            if post:
                if self.headers.get('Origin') not in (None, self.allowed_sidebar_origin):
                    self.send_json(403, {'error': 'Invalid origin'})
                    return True
                if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                    self.send_json(415, {'error': 'JSON required'})
                    return True
                length = int(self.headers.get('Content-Length', '0'))
                if not 1 <= length <= 4096:
                    raise ValueError('Invalid request length')
                payload = json.loads(self.rfile.read(length))
                if (not isinstance(payload, dict)
                        or set(payload) != {'expected_user', 'revision', 'operation'}):
                    raise ValueError('Invalid sidebar request')
                if payload['expected_user'] != user:
                    self.send_json(409, {'error': '登录账号已变化，请刷新后重试'})
                    return True
                value = self.section_store.update(user, payload['revision'], payload['operation'])
            else:
                value = self.section_store.get(user)
            self.send_json(200, {'user': user, **value})
        except SectionConflict as error:
            self.send_json(409, {'error': '侧栏已在其他页面更新，请核对后重试', 'user': user, **error.current})
        except (ValueError, TypeError):
            self.send_json(400, {'error': '分区内容无效、名称重复或分区已不存在'})
        except OSError:
            self.send_json(503, {'error': '侧栏分类暂时无法读取或保存，原记录保留'})
        return True
