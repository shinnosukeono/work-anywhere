#!/usr/bin/env bash
set -eu
umask 077

if [[ $(uname -s) != Linux ]]; then
    echo '请在运行 Agent 的 Linux 机器上安装 Work Anywhere。' >&2
    exit 1
fi
python=""
for candidate in python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
    if "$candidate" -I -c 'import sqlite3, sys, zlib; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        python=$candidate
        break
    fi
done
if [[ -z "$python" ]]; then
    echo '需要 Python 3.10 或更高版本，包含 sqlite3 和 zlib。装好后请重试。' >&2
    exit 1
fi
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT

# Source checkout only. The release builder replaces this block with an embedded archive.
if [[ -z "${BASH_SOURCE[0]:-}" ]]; then
    echo '这是源码入口。请下载发布包 workanywhere-install.sh，或在仓库目录执行 bash install.sh。' >&2
    exit 1
fi
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
"$python" -I "$repo/scripts/build_installer.py" --archive "$tmp/workanywhere.pyz"
# End of source checkout block.

"$python" -I "$tmp/workanywhere.pyz" install "$@"
