from django.core.management.base import BaseCommand, CommandError

from portal.ingestion import graph_search, vector_search
from portal.models import Tenant
from portal.ontology import EX


class Command(BaseCommand):
    help = 'Demonstrate tenant-scoped graph and local vector retrieval for the example item.'

    def add_arguments(self, parser):
        parser.add_argument('tenant_slug')

    def handle(self, *args, **options):
        tenant = Tenant.objects.filter(slug=options['tenant_slug']).first()
        if tenant is None:
            raise CommandError('Tenant does not exist.')
        self.stdout.write('Graph:')
        for claim in graph_search(tenant, str(EX.dependsOn)):
            self.stdout.write(f'  {claim.statement.subject} {claim.statement.predicate} '
                              f'{claim.statement.object} | {claim.evidence.anchor}')
        self.stdout.write('Vector:')
        for score, evidence in vector_search(tenant, 'dependsOn Search')[:3]:
            self.stdout.write(f'  {score:.3f} {evidence.text} | {evidence.anchor}')
