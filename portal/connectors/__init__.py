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

__all__ = [
    'Attachment', 'Connector', 'ConnectorError', 'ConnectorRegistry',
    'ConnectorSource', 'ContentChunk', 'Reconciliation', 'SourceChange',
    'SourceItem', 'SyncBatch', 'ConnectorSyncError', 'registry',
]
