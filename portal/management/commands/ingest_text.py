import hashlib
import sys

from django.core.management.base import BaseCommand, CommandError

from portal.connectors.api import SourceItem
from portal.ingestion import ingest
from portal.models import OntologyVersion, Tenant


class Command(BaseCommand):
    help = 'Index tenant text from --text or stdin. Plain sentences become searchable evidence.'

    def add_arguments(self, parser):
        parser.add_argument('tenant_slug')
        parser.add_argument('--text', help='Text to ingest; otherwise read stdin.')
        parser.add_argument('--source-id', default='cli:notes', help='Stable identity; reuse to replace a note.')
        parser.add_argument('--title', default='CLI notes')
        parser.add_argument('--extract', action='store_true', default=None,
                            help='Propose ontology claims from sentences using the language model.')
        parser.add_argument('--url', default='http://127.0.0.1:8000/tenants/', help='Canonical source URL.')

    def handle(self, *args, **options):
        tenant = Tenant.objects.filter(slug=options['tenant_slug']).first()
        if tenant is None:
            raise CommandError('Tenant does not exist.')
        ontology = OntologyVersion.objects.filter(tenant=tenant, active=True).first()
        if ontology is None:
            raise CommandError('Activate an ontology for this tenant first.')
        if options['text'] is None and sys.stdin.isatty():
            raise CommandError('Supply --text or pipe text on stdin.')
        text = options['text'] if options['text'] is not None else sys.stdin.read()
        if not text.strip():
            raise CommandError('Text must not be empty.')
        try:
            item = SourceItem(source_id=options['source_id'],
                revision=hashlib.sha256(text.encode()).hexdigest(),
                title=options['title'], content=text, canonical_url=options['url'])
            row = ingest(tenant, ontology, item, connector_key='cli', source_key='notes',
                         extract=options['extract'])
        except Exception as exc:
            raise CommandError(f'Ingestion failed: {exc}') from exc
        self.stdout.write(self.style.SUCCESS(f'Indexed {row.source_id} revision {row.revision}'))
        self.stdout.write(f'Inspect: http://127.0.0.1:8000/t/{tenant.slug}/content/{row.pk}/')
        self.stdout.write(f'Review sentence mappings: http://127.0.0.1:8000/t/{tenant.slug}/mappings/')
        self.stdout.write('Model proposals require approval before becoming graph claims. Use --extract to propose mappings.')
