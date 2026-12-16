"""CLI-only session admission and migration of the bridge's local catalog."""
from pathlib import Path

import gemini_links


def _key(item):
    return item.get('provider', 'claude'), item.get('native_id') or item['id']


def _origin(item):
    origin = item.get('gemini_origin') or item.get('session_origin')
    if origin in ('plugin', 'jetbrains', 'vscode', 'claude-vscode', 'codex_vscode'):
        return 'plugin'
    if item.get('desktop_only') or (item.get('provider') == 'gemini' and item.get('native_path')
                                    and Path(item['native_path']).parent.parent.name == 'antigravity'):
        return 'desktop'
    return origin


def _web_owned(item):
    # A completed fork has a separate CLI identity, even if its parent is gone.
    if item.get('desktop_only') or (item.get('native_import_source') and not item.get('gemini_import')):
        return False
    return bool(item.get('continued_from') or not item.get('imported') and
                _origin(item) in (None, 'cli', 'web'))


def select_native(state, sources=None):
    """Run during load and under the catalog lock, before dispatch or publication.

    Remove plugin copies and jobs, including records set aside by earlier builds.
    Keep other unsupported records offline. An incomplete scan must never erase
    a web alias, expose a desktop chat, or replay an old import.
    """
    threads, jobs = state['threads'], state['jobs']
    hidden = state.get('excluded_threads', {})
    held_jobs = state.get('excluded_jobs', {})
    if sources is None:
        # Older Gemini records may only have the native file path. Check the
        # creator once during migration. Normal scans read the CLI store only.
        for item in [*threads.values(), *hidden.values()]:
            if item.get('provider') == 'gemini' and item.get('native_path') and _origin(item) == 'desktop':
                if gemini_links.origin(Path(item['native_path'])) == 'plugin':
                    item['gemini_origin'] = 'plugin'
        sources = ()
    origins = {_key(row): _origin(row) for row in sources}
    changed, purged, owned = set(), set(), set()
    for tid, item in [*hidden.items(), *threads.items()]:
        key = _key(item)
        origin = _origin(item)
        detected = origins.get(key)
        if _web_owned(item):
            owned.add(key)
            continue
        if 'plugin' in (origin, detected):
            threads.pop(tid, None)
            hidden.pop(tid, None)
            purged.add(tid)
            changed.add(tid)
            continue
        if (detected or origin) == 'cli' and origin != 'desktop' and not item.get('native_import_source'):
            if tid in hidden:
                threads[tid] = hidden.pop(tid)
                changed.add(tid)
            continue
        if tid in threads:
            hidden[tid] = threads.pop(tid)
            changed.add(tid)

    for jid, job in list(jobs.items()):
        tid = job.get('thread_id')
        if tid in purged:
            del jobs[jid]
            changed.add(tid)
        elif tid in hidden or job.get('gemini_original_id'):
            held_jobs[jid] = jobs.pop(jid)
            changed.add(tid)
    for jid, job in list(held_jobs.items()):
        tid = job.get('thread_id')
        if tid in purged:
            del held_jobs[jid]
            changed.add(tid)
        elif tid in threads and tid in changed and not job.get('gemini_original_id') and job.get('status') != 'running':
            jobs[jid] = held_jobs.pop(jid)

    for name, records in [('excluded_threads', hidden), ('excluded_jobs', held_jobs)]:
        if records:
            state[name] = records
        else:
            state.pop(name, None)

    blocked = {_key(item) for item in hidden.values()}
    accepted = []
    for row in sources:
        key = _key(row)
        if key in blocked or row['id'] in purged or row.get('desktop_only'):
            continue
        if key in owned:
            # Keep native lock/activity data from sessions the web started.
            field = 'gemini_origin' if key[0] == 'gemini' else 'session_origin'
            row = {**row, field: 'cli'}
        if _origin(row) == 'cli':
            accepted.append(row)
    return accepted, changed
