"""Public connector contract and runnable examples."""

from .api import (
    Attachment,
    Connector,
    ConnectorError,
    ConnectorRegistry,
    ConnectorSyncError,
    ConnectorSource,
    ContentChunk,
    Reconciliation,
    SourceChange,
    SourceItem,
    SyncBatch,
    registry,
)


def install_source(*args, **kwargs):
    from .sync import install_source as install

    return install(*args, **kwargs)


def sync_source(*args, **kwargs):
    from .sync import sync_source as sync

    return sync(*args, **kwargs)

__all__ = [
    'Attachment', 'Connector', 'ConnectorError', 'ConnectorRegistry',
    'ConnectorSource', 'ContentChunk', 'Reconciliation', 'SourceChange',
    'SourceItem', 'SyncBatch', 'ConnectorSyncError', 'install_source',
    'registry', 'sync_source',
]
