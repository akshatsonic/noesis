from django.conf import settings
from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator
import uuid


class Tenant(models.Model):
    name = models.CharField(max_length=120)
    slug = models.SlugField(unique=True)
    mapping_confidence_threshold = models.FloatField(default=0.9,
        validators=[MinValueValidator(0), MaxValueValidator(1)])
    graph_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    join_code_hash = models.CharField(max_length=64, blank=True)

    def __str__(self):
        return self.name


class Membership(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'tenant'], name='unique_tenant_member')]


class DestinationApproval(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    kind = models.CharField(max_length=20)
    url = models.URLField(max_length=500)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    approved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'kind', 'url'], name='unique_destination_approval')]


class SourceRevision(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    source_id = models.CharField(max_length=255)
    revision = models.CharField(max_length=255)
    title = models.CharField(max_length=255)
    content = models.TextField()
    canonical_url = models.URLField(max_length=1000)
    connector_key = models.CharField(max_length=120, default='legacy')
    source_key = models.CharField(max_length=255, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    attachments = models.JSONField(default=list, blank=True)
    parent_source_id = models.CharField(max_length=255, blank=True)
    deleted = models.BooleanField(default=False)
    ontology_version = models.ForeignKey('OntologyVersion', null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'source_id', 'revision'], name='unique_source_revision')]


class UploadedDocument(models.Model):
    """A tenant-private original file and its stable ingestion identity."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    original_name = models.CharField(max_length=255)
    file = models.FileField(upload_to='documents/%Y/%m/%d')
    media_type = models.CharField(max_length=120)
    source_label = models.CharField(max_length=120, blank=True)
    source_url = models.URLField(max_length=1000, blank=True)
    source_id = models.CharField(max_length=255)
    status = models.CharField(max_length=20, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'source_id'], name='unique_tenant_uploaded_document')]


class ConnectorInstallation(models.Model):
    """Tenant-owned connector configuration and source-specific sync checkpoint."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    connector_key = models.CharField(max_length=120)
    source_key = models.CharField(max_length=255)
    config = models.JSONField(default=dict, blank=True)
    cursor = models.JSONField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=['tenant', 'connector_key', 'source_key'], name='unique_tenant_connector_source',
        )]


class OntologyVersion(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    number = models.PositiveIntegerField()
    name = models.CharField(max_length=120)
    source = models.CharField(max_length=20)
    rdf_text = models.TextField()
    active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'number'], name='unique_ontology_version')]


class ReviewDecision(models.Model):
    """Append-only, tenant-owned human decisions independent of graph generations."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    kind = models.CharField(max_length=30)
    source_id = models.CharField(max_length=255, blank=True)
    statement_key = models.CharField(max_length=64, blank=True)
    statement_data = models.JSONField(default=dict, blank=True)
    subject = models.TextField(blank=True)
    predicate = models.TextField(blank=True)
    object = models.TextField(blank=True)
    environment = models.CharField(max_length=120, blank=True)
    effective_after = models.DateTimeField(null=True, blank=True)
    priority = models.IntegerField(default=0)
    reason = models.TextField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)


class MappingProposal(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    source_revision = models.ForeignKey(SourceRevision, on_delete=models.CASCADE)
    ontology_version = models.ForeignKey(OntologyVersion, on_delete=models.PROTECT)
    fingerprint = models.CharField(max_length=64)
    statement_data = models.JSONField()
    evidence = models.TextField()
    anchor = models.URLField(max_length=2000)
    chunk_key = models.CharField(max_length=255)
    start = models.PositiveIntegerField()
    end = models.PositiveIntegerField()
    line_number = models.PositiveIntegerField()
    confidence = models.FloatField()
    status = models.CharField(max_length=20, default='pending')
    reason = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    reviewed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'source_revision', 'ontology_version', 'fingerprint'], name='unique_mapping_proposal')]


# Register lifecycle models while keeping each domain's schema together.
from .entity_models import KnowledgeEntity, EntityMention, EntityResolutionEvent
from .dependency_models import ExtractionRun, MappingDependency, ProposalProvenance, ReconsiderationJob
from .evidence_models import SourceState, SourceChunk, EvidencePolicy, EvidenceSnapshot, SourceLifecycleEvent
