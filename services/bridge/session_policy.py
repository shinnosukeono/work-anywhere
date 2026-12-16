"""Non-destructive catalog reconciliation inside an authenticated bridge scope.

Callers supply only sources admitted by their account/project readers. Origin is
metadata, never an authorization grant or a reason to delete history or jobs.
Legacy held jobs remain held until an explicit recovery action validates them.
"""
import json
import uuid


def identity_key(item, default_provider='claude'):
    """Include explicit scope when present; otherwise the owning bridge scopes it.

    An unknown scope does not match a supplied account or machine. Titles, cwd,
    and matching text never establish identity.
    """
    provider = item.get('provider', default_provider)
    store = None
    if provider == 'gemini':
        store = item.get('native_store')
        path = str(item.get('native_path') or '').replace('\\', '/').lower()
        if '/antigravity-cli/conversations/' in path:
            store = 'cli'
        elif '/antigravity/conversations/' in path:
            store = 'desktop'
    return (item.get('account_id'), item.get('machine_id'), provider,
            item.get('native_id') or item['id'], store)


def catalog_id(threads, source, default_provider='claude'):
    """Retain independent source identities even when their display IDs collide."""
    ident = source['id']
    existing = threads.get(ident)
    if existing is None or identity_key(existing, default_provider) == identity_key(source, default_provider):
        return ident
    identity = identity_key(source, default_provider)
    seed = 'workanywhere-catalog:' + json.dumps(identity, ensure_ascii=False)
    attempt = 0
    while True:
        alias = str(uuid.uuid5(uuid.NAMESPACE_URL, seed + (':' + str(attempt) if attempt else '')))
        owner = threads.get(alias)
        if owner is None or identity_key(owner, default_provider) == identity:
            return alias
        attempt += 1


def select_native(state, sources=None, *, persist=None):
    """Reconcile metadata only. Never cancel, pause, delete, or replay a job.

    A held catalog entry can return only when a fresh authorized scan proves its
    identity. Unknown mappings and conflicting aliases stay intact for review.
    The caller serializes this operation with its catalog lock and persists the
    changed IDs using its existing atomic state writer.
    """
    boot_changed = set()
    if sources is None and not state.get('source_retention_version'):
        pending = {}
        for ident, job in state.get('jobs', {}).items():
            if job.get('_forward_delivery'):
                continue  # Hosting has its own durable owner; this migration is read-only for it.
            item = state['threads'].get(job.get('thread_id'), {})
            origin = item.get('gemini_origin') or item.get('session_origin')
            uncertain = not item or item.get('imported') and (item.get('desktop_only') or
                        origin not in ('cli', 'web') or item.get('native_import_source') and not item.get('gemini_import'))
            if job.get('status') == 'waiting' and uncertain:
                pending[ident] = {**job, 'status': 'recovery_pending',
                                  'recovery_original_status': 'waiting', 'recovery_reason': 'source_review_required'}
                boot_changed.add(job['thread_id'])
        migrated = {**state, 'jobs': {**state.get('jobs', {}), **pending}, 'source_retention_version': 1}
        if persist is not None:
            persist(migrated)
        state['jobs'].update(pending)
        state['source_retention_version'] = 1
    sources = list(sources or ())
    owned = {}
    for item in state['threads'].values():
        origin = item.get('gemini_origin') or item.get('session_origin')
        if not item.get('desktop_only') and (
                not item.get('imported') and origin in (None, 'cli', 'web')
                or item.get('continued_from') and item.get('gemini_import')):
            owned[identity_key(item)] = 'cli'
    # A scanner's current client hint must not rewrite a proven web-created or
    # explicitly imported CLI identity. Preserve the observed hint separately.
    reconciled = []
    for row in sources:
        if identity_key(row) in owned:
            field = 'gemini_origin' if row.get('provider') == 'gemini' else 'session_origin'
            row = {**row, 'observed_origin': row.get(field), field: owned[identity_key(row)]}
        reconciled.append(row)
    sources = reconciled
    admitted = {identity_key(row) for row in sources}
    threads = state['threads']
    hidden = state.get('excluded_threads', {})
    restored = []
    for ident, item in hidden.items():
        if identity_key(item) not in admitted:
            continue
        existing = threads.get(ident)
        if existing is not None and existing != item:
            continue
        restored.append((ident, item))
    # Plan and durably write the migration before mutating live dictionaries.
    # A failed writer leaves the current catalog and every job untouched.
    held = {}
    restored_ids = {ident for ident, _ in restored}
    for ident, job in state.get('jobs', {}).items():
        if job.get('thread_id') in restored_ids and job.get('status') == 'waiting' and not job.get('_forward_delivery'):
            held[ident] = {**job, 'status': 'recovery_pending',
                           'recovery_original_status': 'waiting', 'recovery_reason': 'catalog_recovered'}
    if restored:
        migrated = {**state, 'threads': {**threads, **dict(restored)},
                    'jobs': {**state.get('jobs', {}), **held},
                    'excluded_threads': {key: row for key, row in hidden.items() if key not in restored_ids}}
        audit = [*state.get('recovery_migrations', []),
                 {'version': 1, 'kind': 'restore_catalog',
                  'thread_ids': sorted(restored_ids), 'held_job_ids': sorted(held)}]
        migrated['recovery_migrations'] = audit
        if not migrated['excluded_threads']:
            migrated.pop('excluded_threads')
        if persist is not None:
            persist(migrated)
        state['recovery_migrations'] = audit
        state['jobs'].update(held)
    changed = set(boot_changed)
    for ident, item in restored:
        threads[ident] = item
        del hidden[ident]
        changed.add(ident)
    if hidden:
        state['excluded_threads'] = hidden
    else:
        state.pop('excluded_threads', None)
    # In particular, never transfer excluded_jobs into jobs during discovery.
    # Their original state, attachment IDs, order and receipts must survive.
    return sources, changed
