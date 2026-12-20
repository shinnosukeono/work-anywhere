"""Keep the small language runtime in sync in independently shipped pages.

Run after editing the runtime in apps/mobile/index.html. The hosted login,
personal installer and Connect portal must work without extra asset routes.
"""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BEGIN = '// BEGIN shared language runtime'
END = '// END shared language runtime'
PAGES = (
    'services/api/login_page.py',
    'services/personal/login.html',
    'services/connect/static/connect.js',
    'apps/mobile/meetings.js',
    'apps/mobile/sprout-resources.html',
    'services/api/chenfeng-onboarding.html',
)


def runtime(page):
    start = page.index(BEGIN)
    return page[start:page.index(END, start) + len(END)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    shared = runtime((ROOT / 'apps/mobile/index.html').read_text(encoding='utf-8'))
    for name in PAGES:
        path = ROOT / name
        page = path.read_bytes().decode()
        current = runtime(page)
        if shared != current:
            if args.check:
                raise SystemExit(f'Outdated language runtime in {name}')
            path.write_bytes(page.replace(current, shared).encode())


if __name__ == '__main__':
    main()
