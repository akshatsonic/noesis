from django.conf import settings
from django.db import models


class Tenant(models.Model):
    name = models.CharField(max_length=120)
    slug = models.SlugField(unique=True)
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
    ontology_version = models.ForeignKey('OntologyVersion', null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'source_id', 'revision'], name='unique_source_revision')]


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


class Evidence(models.Model):
    source_revision = models.ForeignKey(SourceRevision, on_delete=models.CASCADE, related_name='evidence')
    line_number = models.PositiveIntegerField()
    text = models.TextField()
    anchor = models.CharField(max_length=500)
    mapped = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['source_revision', 'line_number'], name='unique_evidence_line')]


class RDFStatement(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    subject = models.CharField(max_length=500)
    predicate = models.CharField(max_length=500)
    object = models.TextField()
    object_is_literal = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'subject', 'predicate', 'object', 'object_is_literal'], name='unique_rdf_statement')]


class SourceClaim(models.Model):
    source_revision = models.ForeignKey(SourceRevision, on_delete=models.CASCADE, related_name='claims')
    evidence = models.ForeignKey(Evidence, on_delete=models.CASCADE, related_name='claims')
    ontology_version = models.ForeignKey(OntologyVersion, on_delete=models.PROTECT)
    statement = models.ForeignKey(RDFStatement, on_delete=models.CASCADE, related_name='claims')
    status = models.CharField(max_length=20, default='extracted')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['source_revision', 'evidence', 'statement'], name='unique_source_claim')]


class EvidenceVector(models.Model):
    evidence = models.OneToOneField(Evidence, on_delete=models.CASCADE, related_name='vector')
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    coordinates = models.JSONField()
