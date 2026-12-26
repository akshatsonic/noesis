"""Durable source lifecycle and immutable normalized evidence records."""
from django.db import models


class SourceState(models.Model):
    tenant = models.ForeignKey('portal.Tenant', on_delete=models.CASCADE)
    source_id = models.CharField(max_length=255)
    current_revision = models.ForeignKey('portal.SourceRevision', null=True, on_delete=models.SET_NULL)
    deleted = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'source_id'], name='unique_source_state')]


class SourceChunk(models.Model):
    tenant = models.ForeignKey('portal.Tenant', on_delete=models.CASCADE)
    source_revision = models.ForeignKey('portal.SourceRevision', on_delete=models.CASCADE, related_name='retained_chunks')
    key = models.CharField(max_length=255)
    content_hash = models.CharField(max_length=64)
    text = models.TextField()
    anchor = models.URLField(max_length=2000)
    context = models.JSONField(default=dict)
    line_start = models.PositiveIntegerField()
    embedding_signature = models.CharField(max_length=255)
    embeddings = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['source_revision', 'key'], name='unique_revision_chunk')]


class EvidencePolicy(models.Model):
    tenant = models.OneToOneField('portal.Tenant', on_delete=models.CASCADE)
    keep_source_snapshots = models.BooleanField(default=False)
    retention_days = models.PositiveIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class EvidenceSnapshot(models.Model):
    tenant = models.ForeignKey('portal.Tenant', on_delete=models.CASCADE)
    source_revision = models.OneToOneField('portal.SourceRevision', on_delete=models.CASCADE)
    content_hash = models.CharField(max_length=64)
    content = models.TextField()
    fidelity = models.CharField(max_length=40, default='normalized-source-text')
    created_at = models.DateTimeField(auto_now_add=True)


class SourceLifecycleEvent(models.Model):
    tenant = models.ForeignKey('portal.Tenant', on_delete=models.CASCADE)
    source_id = models.CharField(max_length=255)
    revision = models.CharField(max_length=255, blank=True)
    kind = models.CharField(max_length=30)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
