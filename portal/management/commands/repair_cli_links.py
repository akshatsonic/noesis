from django.core.management.base import BaseCommand
from django.urls import reverse

from portal.graph import GraphStore
from portal.models import MappingProposal, SourceRevision


class Command(BaseCommand):
    help = 'Repair legacy CLI citation URLs pointing at the tenant list.'

    def handle(self, *args, **options):
        old = 'http://127.0.0.1:8000/tenants/'
        count = 0
        for source in SourceRevision.objects.filter(connector_key='cli', canonical_url=old).select_related('tenant'):
            new = 'http://127.0.0.1:8000' + reverse('source_original', args=[source.tenant.slug, source.pk])
            GraphStore().relink_revision(source.tenant, source.source_id, source.revision, old, new)
            for proposal in MappingProposal.objects.filter(source_revision=source, anchor__startswith=old):
                proposal.anchor = new + proposal.anchor[len(old):]
                proposal.save(update_fields=['anchor'])
            source.canonical_url = new
            chunks = source.metadata.get('_chunks', [])
            for chunk in chunks:
                if chunk['anchor'].startswith(old):
                    chunk['anchor'] = new + chunk['anchor'][len(old):]
            source.save(update_fields=['canonical_url', 'metadata'])
            count += 1
        self.stdout.write(f'Repaired {count} CLI source revisions.')
