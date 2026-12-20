"""Read only intentionally published stable feeds and immutable packages."""
from pathlib import Path
import re

NAME = re.compile(r'(?:stable\.json|v[0-9]{4}\.[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,4}-[a-f0-9]{12}\.(?:zip|pyz))')


def release_file(root, kind, name):
    if kind not in ('bridge', 'connect', 'personal') or not NAME.fullmatch(name):
        raise FileNotFoundError()
    root = Path(root).resolve()
    directory = root/kind
    path = directory/name
    if directory.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_size > 48 * 1024 * 1024:
        raise FileNotFoundError()
    return path
