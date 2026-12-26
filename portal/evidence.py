"""Source manifests, bounded retention, and tenant-scoped content deletion."""
import hashlib
import os
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .evidence_models import EvidencePolicy, EvidenceSnapshot, SourceChunk, SourceLifecycleEvent, SourceState
from .graph import GraphStore
from .models import SourceRevision


def content_hash(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def embedding_signature():
    provider = os.environ.get('NOESIS_EMBEDDING_PROVIDER', 'ollama').lower()
    return '|'.join((provider, os.environ.get('NOESIS_EMBEDDING_MODEL',
        'embeddinggemma' if provider == 'ollama' else 'text-embedding-3-large'),
        os.environ.get('NOESIS_EMBEDDING_DIMENSIONS', '768' if provider == 'ollama' else '3072'),
        os.environ.get('NOESIS_EMBEDDING_BASE_URL', '')))


def previous_revision(tenant, source_id):
    state = SourceState.objects.filter(tenant=tenant, source_id=source_id, deleted=False).select_related('current_revision').first()
    if state:
        return state.current_revision
    current = GraphStore().current_revision(tenant, source_id)
    return SourceRevision.objects.filter(tenant=tenant, source_id=source_id, revision=current, deleted=False).first() if current else None


def reusable_chunks(previous, chunks):
    old = list(SourceChunk.objects.filter(source_revision=previous)) if previous else []
    by_key = {row.key: row for row in old}
    hashes = {}
    for row in old:
        hashes.setdefault(row.content_hash, []).append(row)
    reusable = {}
    for chunk in chunks:
        digest = content_hash(chunk.text)
        row = by_key.get(chunk.key)
        if row is None or row.content_hash != digest:
            matches = hashes.get(digest, [])
            row = matches[0] if len(matches) == 1 else None
        if row and row.embedding_signature == embedding_signature():
            reusable[chunk.key] = row
    return reusable


def record_revision(tenant, revision, chunks, vectors, reusable, previous):
    policy, _ = EvidencePolicy.objects.get_or_create(tenant=tenant)
    with transaction.atomic():
        line = 1
        for chunk in chunks:
            SourceChunk.objects.get_or_create(source_revision=revision, key=chunk.key,
                defaults={'tenant': tenant, 'content_hash': content_hash(chunk.text),
                    'text': chunk.text, 'anchor': chunk.anchor, 'context': dict(chunk.context),
                    'line_start': line, 'embedding_signature': embedding_signature(),
                    'embeddings': vectors[chunk.key]})
            line += len(chunk.text.splitlines() or [chunk.text])
        state, created = SourceState.objects.get_or_create(tenant=tenant, source_id=revision.source_id,
            defaults={'current_revision': revision, 'deleted': False})
        if not created and (state.current_revision_id != revision.pk or state.deleted):
            state.current_revision = revision
            state.deleted = False
            state.save(update_fields=['current_revision', 'deleted', 'updated_at'])
        if policy.keep_source_snapshots:
            EvidenceSnapshot.objects.get_or_create(source_revision=revision,
                defaults={'tenant': tenant, 'content_hash': content_hash(revision.content),
                          'content': revision.content, 'fidelity': 'normalized-source-text'})
        if previous is None or previous.pk != revision.pk:
            old_keys = set(SourceChunk.objects.filter(source_revision=previous).values_list('key', flat=True)) if previous else set()
            SourceLifecycleEvent.objects.create(tenant=tenant, source_id=revision.source_id,
                revision=revision.revision, kind='indexed', details={
                    'chunks': len(chunks), 'reused_embeddings': len(reusable),
                    'embedded_chunks': len(chunks) - len(reusable),
                    'changed_chunks': [chunk.key for chunk in chunks if chunk.key not in reusable],
                    'added_chunks': [chunk.key for chunk in chunks if chunk.key not in old_keys and chunk.key not in reusable],
                    'moved_chunks': [key for key, row in reusable.items() if row.key != key],
                    'removed_chunks': sorted(old_keys - {chunk.key for chunk in chunks} - {row.key for row in reusable.values()}),
                    'update_granularity': 'chunk', 'snapshot_fidelity': 'normalized-source-text' if policy.keep_source_snapshots else 'not-retained'})


def delete_source(tenant, source_id, reason='deleted'):
    """Withdraw one source and scrub retained content while keeping tombstone IDs."""
    from .dependencies import notify_source_change, sanitize_source
    from .entities import forget_source_mentions
    from .models import MappingProposal, ReviewDecision, UploadedDocument
    revisions = SourceRevision.objects.filter(tenant=tenant, source_id=source_id)
    upload = UploadedDocument.objects.filter(tenant=tenant, source_id=source_id).first()
    store = GraphStore()
    claims = store.all_claims(tenant)
    exclusive_keys = ({claim.statement.key for claim in claims if claim.source_revision.source_id == source_id}
                      - {claim.statement.key for claim in claims if claim.source_revision.source_id != source_id})
    store.purge_source(tenant, source_id)
    with transaction.atomic():
        notify_source_change(tenant, source_id, '', event='deleted')
        MappingProposal.objects.filter(tenant=tenant, source_revision__in=revisions).delete()
        sanitize_source(tenant, source_id)
        SourceChunk.objects.filter(tenant=tenant, source_revision__in=revisions).delete()
        EvidenceSnapshot.objects.filter(tenant=tenant, source_revision__in=revisions).delete()
        ReviewDecision.objects.filter(tenant=tenant, source_id=source_id).update(
            statement_data={}, subject='', object='', reason='Source evidence removed.')
        ReviewDecision.objects.filter(tenant=tenant, statement_key__in=exclusive_keys).update(
            statement_data={}, subject='', object='', reason='Source evidence removed.')
        revisions.update(content='', title='Deleted source', metadata={}, attachments=[], deleted=True)
        SourceState.objects.update_or_create(tenant=tenant, source_id=source_id,
            defaults={'current_revision': None, 'deleted': True})
        forget_source_mentions(tenant, source_id)
        SourceLifecycleEvent.objects.create(tenant=tenant, source_id=source_id,
            kind='deleted', details={'reason': reason, 'content_purged': True})
        if upload:
            upload.status = 'deleted'
            upload.save(update_fields=['status'])
    if upload and upload.file:
        upload.file.delete(save=False)
        upload.file = ''
        upload.save(update_fields=['file'])


def expire_evidence(tenant, *, now=None, dry_run=False):
    policy, _ = EvidencePolicy.objects.get_or_create(tenant=tenant)
    if policy.retention_days is None:
        return []
    cutoff = (now or timezone.now()) - timedelta(days=policy.retention_days)
    states = SourceState.objects.filter(tenant=tenant, deleted=False, updated_at__lte=cutoff)
    source_ids = list(states.values_list('source_id', flat=True))
    current_ids = SourceState.objects.filter(tenant=tenant, deleted=False, current_revision__isnull=False).values_list('current_revision_id', flat=True)
    historical = list(SourceRevision.objects.filter(tenant=tenant, deleted=False,
        retained_chunks__created_at__lte=cutoff).exclude(pk__in=current_ids).distinct())
    historical_labels = [f'{revision.source_id}@{revision.revision}' for revision in historical
                         if revision.source_id not in source_ids]
    if not dry_run:
        for source_id in source_ids:
            delete_source(tenant, source_id, reason='retention_expired')
        for revision in historical:
            if revision.source_id not in source_ids:
                expire_revision(tenant, revision)
    return source_ids + historical_labels


def expire_revision(tenant, revision):
    """Purge an old evidence revision without withdrawing its current successor."""
    from .dependencies import sanitize_revision, notify_revision_expiry
    from .entities import prune_source_mentions
    from .models import MappingProposal
    if revision.tenant_id != tenant.pk:
        raise ValueError('The evidence revision belongs to another tenant.')
    if SourceState.objects.filter(tenant=tenant, current_revision=revision, deleted=False).exists():
        raise ValueError('Use source expiry for the active evidence revision.')
    notify_revision_expiry(tenant, revision)
    GraphStore().purge_source(tenant, revision.source_id, revision=revision.revision)
    with transaction.atomic():
        MappingProposal.objects.filter(tenant=tenant, source_revision=revision).delete()
        sanitize_revision(tenant, revision)
        SourceChunk.objects.filter(tenant=tenant, source_revision=revision).delete()
        EvidenceSnapshot.objects.filter(tenant=tenant, source_revision=revision).delete()
        revision.content, revision.title, revision.metadata, revision.attachments, revision.deleted = '', 'Expired source revision', {}, [], True
        revision.save(update_fields=['content', 'title', 'metadata', 'attachments', 'deleted'])
        prune_source_mentions(tenant, revision.source_id, GraphStore().all_claims(tenant))
        SourceLifecycleEvent.objects.create(tenant=tenant, source_id=revision.source_id,
            revision=revision.revision, kind='revision_expired', details={'content_purged': True})
