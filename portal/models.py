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

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'source_id', 'revision'], name='unique_source_revision')]
