"""Extraction lineage and durable, tenant-scoped reconsideration work."""
from django.db import models


class ExtractionRun(models.Model):
    tenant = models.ForeignKey('portal.Tenant', on_delete=models.CASCADE)
    source_revision = models.ForeignKey('portal.SourceRevision', on_delete=models.CASCADE)
    ontology_version = models.ForeignKey('portal.OntologyVersion', on_delete=models.PROTECT)
    chunk_key = models.CharField(max_length=255)
    chunk_hash = models.CharField(max_length=64)
    chunk_text = models.TextField(blank=True)
    chunk_anchor = models.URLField(max_length=2000)
    chunk_context = models.JSONField(default=dict)
    status = models.CharField(max_length=30, default='not_attempted')
    reason = models.CharField(max_length=80, blank=True)
    detail = models.TextField(blank=True)
    candidates = models.JSONField(default=list)
    model = models.CharField(max_length=255, blank=True)
    provider = models.CharField(max_length=80, blank=True)
    model_version = models.CharField(max_length=255, blank=True)
    extractor_version = models.CharField(max_length=80, blank=True)
    prompt_version = models.CharField(max_length=80, blank=True)
    configuration = models.JSONField(default=dict)
    context_fingerprint = models.CharField(max_length=64, blank=True)
    context_dependencies = models.JSONField(default=list)
    confidence_threshold = models.FloatField(default=.9)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=['tenant', 'source_revision', 'chunk_key'], name='extraction_source_chunk')]


class MappingDependency(models.Model):
    tenant = models.ForeignKey('portal.Tenant', on_delete=models.CASCADE)
    run = models.ForeignKey(ExtractionRun, on_delete=models.CASCADE, related_name='dependencies')
    kind = models.CharField(max_length=30)
    target_key = models.CharField(max_length=1000)
    snapshot = models.JSONField(default=dict)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['run', 'kind', 'target_key'], name='unique_mapping_dependency')]
        indexes = [models.Index(fields=['tenant', 'kind', 'target_key'], name='mapping_dependency_target')]


class ProposalProvenance(models.Model):
    proposal = models.OneToOneField('portal.MappingProposal', on_delete=models.CASCADE, related_name='provenance')
    run = models.ForeignKey(ExtractionRun, on_delete=models.RESTRICT, related_name='proposal_provenance')
    assertion_kind = models.CharField(max_length=20, default='extracted')
    publication = models.CharField(max_length=30, default='pending')
    publication_threshold = models.FloatField(null=True)
    published_at = models.DateTimeField(null=True)


class ReconsiderationJob(models.Model):
    tenant = models.ForeignKey('portal.Tenant', on_delete=models.CASCADE)
    run = models.ForeignKey(ExtractionRun, on_delete=models.CASCADE, related_name='jobs')
    trigger_key = models.CharField(max_length=64)
    trigger_kind = models.CharField(max_length=40)
    trigger_snapshot = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default='pending')
    attempts = models.PositiveIntegerField(default=0)
    max_attempts = models.PositiveIntegerField(default=3)
    last_error = models.TextField(blank=True)
    lease_expires_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    result_run = models.ForeignKey(ExtractionRun, null=True, on_delete=models.SET_NULL, related_name='result_jobs')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'run', 'trigger_key'], name='unique_reconsideration_trigger')]
