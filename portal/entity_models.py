"""Source mentions and durable canonical identity, independent of graph claims."""
import uuid

from django.db import models


class KnowledgeEntity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey('portal.Tenant', on_delete=models.CASCADE)
    label = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def iri(self):
        return f'https://noesis.example/entity/{self.tenant.graph_id}/canonical/{self.pk}'


class EntityMention(models.Model):
    tenant = models.ForeignKey('portal.Tenant', on_delete=models.CASCADE)
    source_id = models.CharField(max_length=255)
    iri = models.TextField()
    original_entity = models.ForeignKey(KnowledgeEntity, on_delete=models.RESTRICT, related_name='original_mentions')
    canonical_entity = models.ForeignKey(KnowledgeEntity, on_delete=models.RESTRICT, related_name='mentions')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'source_id', 'iri'], name='unique_source_entity_mention')]


class EntityResolutionEvent(models.Model):
    tenant = models.ForeignKey('portal.Tenant', on_delete=models.CASCADE)
    decision = models.OneToOneField('portal.ReviewDecision', on_delete=models.RESTRICT)
    before = models.JSONField(default=list)
    after = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
