from django.core.management.base import BaseCommand, CommandError

from portal.evidence import expire_evidence
from portal.models import Tenant


class Command(BaseCommand):
    help = 'Preview evidence retention expiry for one tenant; use --apply to purge expired content.'

    def add_arguments(self, parser):
        parser.add_argument('tenant_slug')
        parser.add_argument('--apply', action='store_true')

    def handle(self, *args, **options):
        tenant = Tenant.objects.filter(slug=options['tenant_slug']).first()
        if tenant is None:
            raise CommandError('Tenant does not exist.')
        sources = expire_evidence(tenant, dry_run=not options['apply'])
        self.stdout.write(('Expired' if options['apply'] else 'Would expire') + f' {len(sources)} source(s).')
        for source_id in sources:
            self.stdout.write(source_id)
