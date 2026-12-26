from django.core.management.base import BaseCommand, CommandError

from portal.evidence import delete_source
from portal.models import SourceRevision, Tenant


class Command(BaseCommand):
    help = 'Delete one tenant source and purge its retained content, claims, and vectors.'

    def add_arguments(self, parser):
        parser.add_argument('tenant_slug')
        parser.add_argument('source_id')
        parser.add_argument('--reason', default='operator_deletion')

    def handle(self, *args, **options):
        tenant = Tenant.objects.filter(slug=options['tenant_slug']).first()
        if tenant is None:
            raise CommandError('Tenant does not exist.')
        if not SourceRevision.objects.filter(tenant=tenant, source_id=options['source_id']).exists():
            raise CommandError('Source does not exist in this tenant.')
        delete_source(tenant, options['source_id'], reason=options['reason'])
        self.stdout.write('Source content and derived knowledge removed.')
