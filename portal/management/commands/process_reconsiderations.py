from django.core.management.base import BaseCommand, CommandError

from portal.jobs import run_pending
from portal.models import Tenant


class Command(BaseCommand):
    help = 'Process a bounded batch of dependency-triggered extraction jobs for one tenant.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant-slug', required=True)
        parser.add_argument('--limit', type=int, default=20)
        parser.add_argument('--retry-failed', action='store_true')

    def handle(self, *args, **options):
        tenant = Tenant.objects.filter(slug=options['tenant_slug']).first()
        if tenant is None:
            raise CommandError('Tenant does not exist.')
        try:
            jobs = run_pending(tenant, limit=options['limit'], retry_failed=options['retry_failed'])
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        for job in jobs:
            self.stdout.write(f'Job {job.pk}: {job.status} (attempt {job.attempts})')
        self.stdout.write(f'Processed {len(jobs)} jobs; no source embeddings were regenerated.')
