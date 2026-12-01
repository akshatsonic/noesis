"""Fourth connector example: a structured release bulletin feed."""

from .api import (
    Attachment,
    ConnectorError,
    ConnectorSource,
    ContentChunk,
    Reconciliation,
    SourceChange,
    SourceItem,
    SyncBatch,
)


class ReleaseBulletinConnector:
    key = 'release-bulletin'
    name = 'Release bulletin (example connector)'

    def discover_sources(self, config):
        catalog = str(config.get('catalog', '')).strip()
        if not catalog:
            raise ConnectorError('Set a non-empty "catalog" in this tenant’s connector configuration.')
        url = str(config.get('base_url', 'https://bulletins.example/catalogs')).rstrip('/')
        return (ConnectorSource(catalog, f'Releases: {catalog}', f'{url}/{catalog}'),)

    def fetch_changes(self, source, cursor, config):
        """Provide fixture data in config so the demo is reproducible and offline."""
        entries = config.get('entries')
        if entries is None:
            entries = [{
                'id': '2026.1', 'revision': 'sha256:release-2026-1',
                'title': 'Atlas 2026.1 release bulletin',
                'url': f'{source.canonical_url}/2026.1',
                'sections': [
                    {'id': 'overview', 'text': 'Product: Atlas\nname: Atlas 2026.1'},
                    {'id': 'dependencies', 'text': 'dependsOn: Search'},
                    {'id': 'ownership', 'text': 'Owner: Release engineering'},
                ],
                'attachments': [{
                    'id': 'notes-pdf', 'title': 'Release notes PDF',
                    'url': f'{source.canonical_url}/2026.1/release-notes.pdf',
                    'media_type': 'application/pdf',
                }],
            }]
        if not isinstance(entries, list):
            raise ConnectorError('"entries" must be a list of release bulletin records.')
        revisions = cursor.get('revisions', {}) if isinstance(cursor, dict) else {}
        changes = []
        live_ids = set()
        next_revisions = {}
        for record in entries:
            try:
                source_id = str(record['id'])
                sections = record['sections']
                link = str(record['url'])
                title = str(record['title'])
                revision = str(record['revision'])
                content = '\n'.join(section['text'] for section in sections)
                chunks = tuple(ContentChunk(
                    key=str(section['id']), text=str(section['text']),
                    anchor=f'{link}#section={section["id"]}',
                    context={'parent_document': source_id, 'section': section['id']},
                ) for section in sections)
                attachments = tuple(Attachment(
                    source_id=str(attachment['id']), title=str(attachment['title']),
                    canonical_url=str(attachment['url']),
                    media_type=str(attachment.get('media_type', 'application/octet-stream')),
                ) for attachment in record.get('attachments', []))
            except (KeyError, TypeError) as exc:
                raise ConnectorError(
                    f'Entry at position {len(changes)} is missing a valid id, revision, title, '
                    f'url, or sections field: {exc}.'
                ) from exc
            live_ids.add(source_id)
            next_revisions[source_id] = revision
            if revisions.get(source_id) != revision:
                changes.append(SourceChange(item=SourceItem(
                    source_id=source_id, revision=revision, title=title, content=content,
                    canonical_url=link,
                    metadata={'release_channel': source.key, 'format': 'sectioned-bulletin'},
                    attachments=attachments, chunks=chunks,
                    thread_context={'release_catalog': source.key},
                )))
        return SyncBatch(
            changes=tuple(changes), next_cursor={'revisions': next_revisions},
            reconciliation=Reconciliation(complete=True, present_source_ids=frozenset(live_ids)),
        )
