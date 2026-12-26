"""Bounded worker for dependency-triggered extraction; embeddings are untouched."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .dependency_models import ExtractionRun, ReconsiderationJob


def _current_source(run):
    from .evidence_models import SourceState
    state = SourceState.objects.filter(tenant=run.tenant, source_id=run.source_revision.source_id).first()
    if state:
        return not state.deleted and state.current_revision_id == run.source_revision_id
    from .graph import GraphStore
    return GraphStore().current_revision(run.tenant, run.source_revision.source_id) == run.source_revision.revision


def run_job(tenant, job_id, *, retry_failed=False):
    from .connectors.api import ContentChunk, SourceItem
    from .mapping import generate_proposals
    from .models import MappingProposal

    now = timezone.now()
    with transaction.atomic():
        job = ReconsiderationJob.objects.select_for_update().select_related(
            'run__source_revision', 'run__ontology_version', 'run__tenant').get(tenant=tenant, pk=job_id)
        if job.status in ('succeeded', 'stale') or job.attempts >= job.max_attempts:
            return job
        if job.status == 'running' and job.lease_expires_at and job.lease_expires_at > now:
            return job
        if job.status == 'failed' and not retry_failed:
            return job
        run = job.result_run if job.status == 'failed' and job.result_run_id else job.run
        source, ontology = run.source_revision, run.ontology_version
        latest = ExtractionRun.objects.filter(tenant=tenant, source_revision=source,
            ontology_version=ontology, chunk_key=run.chunk_key).order_by('-pk').first()
        human_review = MappingProposal.objects.filter(tenant=tenant, source_revision=source,
            chunk_key=run.chunk_key, status__in=['approved', 'rejected']).exists()
        if (source.deleted or not ontology.active or not _current_source(run) or human_review
                or latest is None or latest.pk != run.pk):
            job.status, job.last_error = 'stale', 'Source, ontology, extraction or human review superseded this work.'
            job.finished_at = now
            job.save(update_fields=['status', 'last_error', 'finished_at'])
            return job
        job.status = 'running'
        job.attempts += 1
        job.started_at, job.finished_at = now, None
        job.lease_expires_at = now + timedelta(minutes=10)
        job.save(update_fields=['status', 'attempts', 'started_at', 'finished_at', 'lease_expires_at'])
    try:
        item = SourceItem(source.source_id, source.revision, source.title, source.content, source.canonical_url,
                          metadata=source.metadata, connector_key=source.connector_key, source_key=source.source_key)
        chunk = ContentChunk(run.chunk_key, run.chunk_text, run.chunk_anchor, run.chunk_context)
        generate_proposals(tenant, ontology, item, (chunk,))
        result = ExtractionRun.objects.filter(tenant=tenant, source_revision=source,
            chunk_key=run.chunk_key, created_at__gte=now).order_by('-pk').first()
        job.status, job.last_error, job.result_run = 'succeeded', '', result
    except Exception as exc:
        job.status, job.last_error = 'failed', str(exc)
        job.result_run = ExtractionRun.objects.filter(tenant=tenant, source_revision=source,
            chunk_key=run.chunk_key, created_at__gte=now).order_by('-pk').first()
    job.finished_at = timezone.now()
    job.lease_expires_at = None
    job.save(update_fields=['status', 'last_error', 'result_run', 'finished_at', 'lease_expires_at'])
    return job


def run_pending(tenant, *, limit=20, retry_failed=False):
    if not 1 <= limit <= 100:
        raise ValueError('Process between 1 and 100 jobs per invocation.')
    statuses = ['pending'] + (['failed'] if retry_failed else [])
    expired = ReconsiderationJob.objects.filter(tenant=tenant, status='running',
        lease_expires_at__lt=timezone.now()).values_list('pk', flat=True)
    queued = list(ReconsiderationJob.objects.filter(tenant=tenant, status__in=statuses).order_by('pk')
                  .values_list('pk', flat=True)[:limit])
    queued.extend(pk for pk in expired[:limit] if pk not in queued)
    return [run_job(tenant, pk, retry_failed=retry_failed) for pk in queued[:limit]]
