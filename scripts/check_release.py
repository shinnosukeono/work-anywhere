"""Reproducible local release checks. Fixtures only; never deploys or calls paid models."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BROWSERS = (
    'languages auth_expiry cli_send_failure native_commands gemini_commands provider_machine_race submission_ack split_screen '
    'codex_message_sync history_rev queue_edit queue_cancel queue_recovery draft_process_restart '
    'svg_preview markdown updates avatar_sync navigation new_session_title message_timestamps '
    'thread_pin thread_delete model_menu streaming sidebar_sections'
).split()
INTEGRATIONS = {'test_web_login.py', 'test_acceptance_deep.py'}
# This is a client for an existing local lab, invoked by test_acceptance_deep.py.
HELPERS = {'test_acceptance_lab.py'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', choices=('backend', 'browser', 'integration', 'all'), default='all')
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--connect-python', help='Optional separate interpreter with Connect dependencies')
    parser.add_argument('--jobs', type=int, choices=range(1, 5), default=2)
    parser.add_argument('--match', nargs='+', help='Run only group paths matching these glob patterns')
    parser.add_argument('--output', type=Path, required=True, help='New directory for JSON evidence and individual logs')
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    commands = []
    if args.suite in ('backend', 'all'):
        for directory in ('scripts', 'services/api', 'services/runner'):
            for path in sorted((ROOT/directory).glob('test_*.py')):
                if path.name in INTEGRATIONS | HELPERS:
                    continue
                python = (args.connect_python or args.python) if path.name.startswith(
                    ('test_connect', 'test_personal', 'test_release_updates')) else args.python
                command = [python, '-B', str(path)]
                if path.name == 'test_connect.py' and args.suite == 'all':
                    command.append('--ui')
                commands.append((str(path.relative_to(ROOT)), command))
    if args.suite in ('browser', 'all'):
        commands += [(f'scripts/test_mobile_{name}.cjs', ['node', f'scripts/test_mobile_{name}.cjs']) for name in BROWSERS]
    if args.suite in ('integration', 'all'):
        commands += [(f'scripts/{name}', [args.python, '-B', f'scripts/{name}']) for name in sorted(INTEGRATIONS)]
        if args.suite == 'integration':
            commands.append(('scripts/test_connect.py:ui', [args.connect_python or args.python, '-B',
                'scripts/test_connect.py', '--ui', 'Connect.test_ui', 'Connect.test_ui_shared',
                'Connect.test_ui_password_only_shared', 'Connect.test_ui_email_recovery_shared']))
    if args.match:
        commands = [item for item in commands if any(fnmatchcase(item[0], pattern) for pattern in args.match)]
        if not commands:
            parser.error('--match did not select any checks')
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ('WORKANYWHERE_', 'WORK_ANYWHERE_', 'VOICEIDE_', 'WA_', 'OPENAI_', 'ANTHROPIC_', 'XDG_'))
        and k not in ('CODEX_HOME', 'CODEX_API_KEY', 'CHATGPT_AUTH_TOKEN', 'CLAUDE_CODE_OAUTH_TOKEN')}
    env.update(PYTHONDONTWRITEBYTECODE='1',
        PATH=str(Path(args.python).resolve().parent)+os.pathsep+env.get('PATH', ''),
        PYTHONPATH=os.pathsep.join(str(ROOT/p) for p in
            ('services/api', 'services/bridge', 'services/runner', 'services/connect', 'services/personal', 'scripts')))
    # Resolve the installed browser before each test receives an isolated HOME.
    # Otherwise Playwright would look for its cache inside an empty temporary home.
    if not env.get('CHROME_PATH'):
        try:
            executable = subprocess.check_output(['node', '-e',
                "process.stdout.write(require(process.env.PLAYWRIGHT_MODULE||'playwright').chromium.executablePath())"],
                cwd=ROOT, env=env, text=True, stderr=subprocess.PIPE, timeout=15).strip()
            if Path(executable).is_file():
                env['CHROME_PATH'] = executable
        except (OSError, subprocess.SubprocessError):
            pass  # Missing dependencies must fail their selected checks, never count as a pass.
    results = []

    def run(item):
        name, command = item
        log = output/(name.replace('/', '__').replace(':', '-')+'.log')
        started = time.monotonic()
        code, outcome = None, 'fail'
        with tempfile.TemporaryDirectory(prefix='wa-release-check-') as home, log.open('wb') as stream:
            try:
                process = subprocess.Popen(command, cwd=ROOT, env={**env, 'HOME':home},
                    stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
                try:
                    code = process.wait(timeout=600)
                    outcome = 'pass' if code == 0 else 'fail'
                except subprocess.TimeoutExpired:
                    outcome = 'timeout'
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
            except OSError as error:
                stream.write(str(error).encode())
        content = log.read_text(errors='replace')
        count = re.search(r'Ran (\d+) tests? in', content)
        skipped = re.search(r'skipped=(\d+)', content)
        return dict(path=name, outcome=outcome, exit_code=code, seconds=round(time.monotonic()-started, 2),
            unittest_cases=int(count[1]) if count else None,
            skipped_cases=int(skipped[1]) if skipped else 0, log=log.name)

    def save():
        evidence = dict(checked_at=datetime.now(timezone.utc).isoformat(), suite=args.suite, match=args.match,
            source_head=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
            working_tree_dirty=bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True).strip()),
            platform=sys.platform, groups=len(commands), completed=len(results),
            outcomes={s:sum(r['outcome']==s for r in results) for s in ('pass','fail','timeout')},
            unittest_cases=sum(r['unittest_cases'] or 0 for r in results),
            skipped_cases=sum(r['skipped_cases'] for r in results), results=sorted(results, key=lambda r:r['path']))
        temporary = output/'results.pending'
        temporary.write_text(json.dumps(evidence, ensure_ascii=False, indent=2)+'\n')
        temporary.replace(output/'results.json')

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for future in as_completed([pool.submit(run, item) for item in commands]):
            result = future.result()
            results.append(result)
            save()
            print(f"{len(results)}/{len(commands)} {result['outcome']}: {result['path']}", flush=True)
    print(str(output/'results.json'), flush=True)
    return int(any(result['outcome'] != 'pass' for result in results))


if __name__ == '__main__':
    raise SystemExit(main())
