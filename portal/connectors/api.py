"""Stable, source-neutral contracts for independently developed connectors."""

from dataclasses import dataclass, field
from importlib.metadata import entry_points
import logging
from typing import Any, Mapping, Protocol, Sequence
from urllib.parse import urlparse


logger = logging.getLogger(__name__)


class ConnectorError(Exception):
    """Connector failure; caller must sanitize messages from external packages."""


class ConnectorSyncError(ConnectorError):
    """A connector sync failed without advancing its saved source cursor."""


@dataclass(frozen=True)
class ConnectorSource:
    key: str
    title: str
    canonical_url: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        _validate_identity(self.key, self.title, self.canonical_url, 'discovered source')


@dataclass(frozen=True)
class Attachment:
    source_id: str
    title: str
    canonical_url: str
    media_type: str = 'application/octet-stream'
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        _validate_identity(self.source_id, self.title, self.canonical_url, 'attachment')


@dataclass(frozen=True)
class ContentChunk:
    """Connector-chosen extraction unit with a location in the original item."""

    key: str
    text: str
    anchor: str
    context: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.key.strip() or not self.text.strip():
            raise ConnectorError('Every content chunk needs a stable key and non-empty normalized text.')
        _validate_url(self.anchor, f'content chunk {self.key!r} evidence anchor')


@dataclass(frozen=True)
class SourceItem:
    """One normalized source revision; source IDs are stable within a connector source."""

    source_id: str
    revision: str
    title: str
    content: str
    canonical_url: str
    metadata: Mapping[str, Any] = field(default_factory=dict)
    attachments: Sequence[Attachment] = ()
    parent_source_id: str = ''
    chunks: Sequence[ContentChunk] = ()
    thread_context: Mapping[str, Any] = field(default_factory=dict)
    connector_key: str = 'legacy'
    source_key: str = ''

    def __post_init__(self):
        _validate_identity(self.source_id, self.title, self.canonical_url, 'source item')
        if not str(self.revision).strip():
            raise ConnectorError(f'Source item {self.source_id!r} needs a stable revision token.')
        chunk_keys = [chunk.key for chunk in self.chunks]
        if len(chunk_keys) != len(set(chunk_keys)):
            raise ConnectorError(f'Source item {self.source_id!r} contains duplicate chunk keys.')


def _validate_url(value, label):
    parsed = urlparse(value)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        raise ConnectorError(f'{label} must be an absolute http(s) URL; received {value!r}.')


def _validate_identity(key, title, canonical_url, label):
    if not str(key).strip() or not str(title).strip():
        raise ConnectorError(f'Every {label} needs a non-empty stable key and display title.')
    _validate_url(canonical_url, f'{label} canonical link')


@dataclass(frozen=True)
class SourceChange:
    item: SourceItem | None = None
    deleted_source_id: str = ''

    def __post_init__(self):
        has_item = self.item is not None
        has_deletion = bool(self.deleted_source_id)
        if has_item == has_deletion:
            raise ValueError('A source change must contain exactly one item or deletion ID.')


@dataclass(frozen=True)
class Reconciliation:
    """A complete, authoritative live-ID set; incomplete scans must not delete."""

    complete: bool
    present_source_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class SyncBatch:
    changes: Sequence[SourceChange]
    next_cursor: Any
    reconciliation: Reconciliation | None = None


class Connector(Protocol):
    key: str
    name: str

    def discover_sources(self, config: Mapping[str, Any]) -> Sequence[ConnectorSource]:
        """Validate tenant config and return the sources it can expose."""

    def fetch_changes(
        self, source: ConnectorSource, cursor: Any, config: Mapping[str, Any],
    ) -> SyncBatch:
        """Return changes and a source-native cursor that advances only after commit."""


class ConnectorRegistry:
    """Explicit registry with optional `noesis.connectors` Python entry points."""

    def __init__(self):
        self._connectors: dict[str, Connector] = {}
        self._entry_points_loaded = False
        self._load_errors: list[str] = []

    def register(self, connector: Connector) -> None:
        if not connector.key or not connector.name:
            raise ValueError('A connector must declare a stable key and display name.')
        if connector.key in self._connectors:
            raise ValueError(f'Connector key {connector.key!r} is already registered.')
        self._connectors[connector.key] = connector

    def get(self, key: str) -> Connector:
        self._load_entry_points()
        try:
            return self._connectors[key]
        except KeyError as exc:
            raise ConnectorError(
                f'Connector {key!r} is unavailable. Install its package and register its '
                '`noesis.connectors` entry point.'
            ) from exc

    def all(self) -> tuple[Connector, ...]:
        self._load_entry_points()
        return tuple(self._connectors[key] for key in sorted(self._connectors))

    def load_errors(self) -> tuple[str, ...]:
        self._load_entry_points()
        return tuple(self._load_errors)

    def contains(self, key: str, *, load: bool = True) -> bool:
        if load:
            self._load_entry_points()
        return key in self._connectors

    def _load_entry_points(self) -> None:
        if self._entry_points_loaded:
            return
        try:
            points = entry_points()
            points = (points.select(group='noesis.connectors') if hasattr(points, 'select')
                      else points.get('noesis.connectors', ()))
        except Exception:
            logger.exception('Could not discover connector entry points')
            self._load_errors.append(
                'Could not discover installed connector packages; check package metadata and server logs.'
            )
            self._entry_points_loaded = True
            return
        for point in points:
            try:
                connector = point.load()
                connector = connector() if isinstance(connector, type) else connector
                if point.name in self._connectors:
                    raise ValueError(f'Connector key {point.name!r} is already registered.')
                if connector.key != point.name:
                    raise ValueError('The connector key must match its entry point name.')
                self.register(connector)
            except Exception as exc:
                logger.exception('Could not load connector entry point %s', point.name)
                self._load_errors.append(
                    f'Could not load connector entry point {point.name!r}; '
                    'check its package, dependencies, constructor, and connector key.'
                )
        self._entry_points_loaded = True


registry = ConnectorRegistry()
