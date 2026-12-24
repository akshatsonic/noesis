"""Selected GitHub branch code, pinned to an immutable commit for every scan."""

import base64
import binascii
import json
import os
import re
import urllib.error
import urllib.request
from urllib.parse import quote

from .api import (ConnectorError, ConnectorSource, ContentChunk, Reconciliation,
                  SourceChange, SourceItem, SyncBatch)


class GitHubConnector:
    key = 'github'
    name = 'GitHub code'

    def _configuration(self, config):
        repository = str(config.get('repository', '')).strip()
        branch = str(config.get('branch', '')).strip()
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
            raise ConnectorError('Set repository to owner/repository.')
        if not branch or len(branch) > 255:
            raise ConnectorError('Set a selected branch name.')
        token_env = str(config.get('token_env', '')).strip()
        if token_env and (not re.fullmatch(r'NOESIS_GITHUB_TOKEN[A-Za-z0-9_]*', token_env)
                          or not os.environ.get(token_env)):
            raise ConnectorError('The configured token_env must name a populated NOESIS_GITHUB_TOKEN server environment variable.')
        return repository, branch

    def _get(self, path, config):
        headers = {'Accept': 'application/vnd.github+json',
                   'X-GitHub-Api-Version': '2026-03-10', 'User-Agent': 'Noesis'}
        token_env = config.get('token_env')
        if token_env:
            headers['Authorization'] = f'Bearer {os.environ[token_env]}'
        request = urllib.request.Request(f'https://api.github.com{path}', headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise ConnectorError('GitHub request failed. Check repository access, branch, token and rate limits.') from exc

    def discover_sources(self, config):
        repository, branch = self._configuration(config)
        return (ConnectorSource(
            f'{repository}@{branch}', f'{repository} / {branch}',
            f'https://github.com/{repository}/tree/{quote(branch, safe="")}',
            {'repository': repository, 'branch': branch},
        ),)

    def fetch_changes(self, source, cursor, config):
        repository, branch = self._configuration(config)
        if source.key != f'{repository}@{branch}':
            raise ConnectorError('Source does not match the selected repository and branch.')
        root = f'/repos/{repository}'
        head = self._get(f'{root}/branches/{quote(branch, safe="")}', config)
        commit = head['commit']['sha']
        tree_sha = head['commit']['commit']['tree']['sha']
        if isinstance(cursor, dict) and cursor.get('commit') == commit:
            return SyncBatch((), cursor)
        tree = self._get(f'{root}/git/trees/{tree_sha}?recursive=1', config)
        if tree.get('truncated'):
            raise ConnectorError('GitHub tree is truncated; scan stopped without reconciling deletions.')
        changes, live_ids, skipped = [], set(), []
        for entry in tree['tree']:
            if entry['type'] != 'blob' or entry.get('mode') not in ('100644', '100755'):
                continue  # Symlinks and submodules are not followed.
            path = entry['path']
            if entry.get('size', 0) > 1_000_000:
                skipped.append(path)
                continue
            blob = self._get(f'{root}/git/blobs/{entry["sha"]}', config)
            try:
                if blob.get('encoding') != 'base64':
                    raise ConnectorError('GitHub returned an unsupported blob encoding.')
                content = base64.b64decode(blob['content']).decode('utf-8')
            except (UnicodeDecodeError, binascii.Error):
                skipped.append(path)
                continue
            if '\x00' in content or not content.strip():
                skipped.append(path)
                continue
            link = f'https://github.com/{repository}/blob/{commit}/{quote(path, safe="/")}'
            context = {'repository': repository, 'branch': branch, 'commit': commit,
                       'path': path, 'blob': entry['sha']}
            chunks = tuple(ContentChunk(
                key=str(number), text=line, anchor=f'{link}#L{number}',
                context={**context, 'start_line': number, 'end_line': number},
            ) for number, line in enumerate(content.splitlines(), 1) if line.strip())
            live_ids.add(path)
            changes.append(SourceChange(item=SourceItem(
                source_id=path, revision=commit, title=path, content=content,
                canonical_url=link, metadata=context, chunks=chunks,
            )))
        return SyncBatch(tuple(changes), {'commit': commit, 'skipped_paths': skipped},
                         Reconciliation(True, frozenset(live_ids)))
