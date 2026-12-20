# Included only in Connect. Set up an isolated runtime on explicit opt-in.
for option in "$@"; do
    if [[ "$option" != --e2ee ]]; then continue; fi
    if ! "$python" -I -c 'import cryptography, qrcode' 2>/dev/null; then
        runtime="$HOME/.local/share/workanywhere-connect/e2ee-runtime"
        "$python" -I - "$runtime" <<'WA_PRIVATE'
import os, pathlib, sys
runtime = pathlib.Path(sys.argv[1])
for folder in (runtime.parent, runtime):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink() or folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077:
        sys.exit("加密运行环境需要当前用户独占的私有目录")
WA_PRIVATE
        echo '正在为 Connect 安装独立的端到端加密运行环境…'
        if [[ ! -x "$runtime/bin/python" ]]; then
            "$python" -I -m venv "$runtime"
        fi
        python="$runtime/bin/python"
        "$python" -I -m pip install --disable-pip-version-check --only-binary=:all: __WA_E2EE_DEPS__
    fi
    break
done
