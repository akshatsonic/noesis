# Provide a common source connector interface

GitHub, Slack, and Confluence will use the same source-extraction interface exposed to external contributors. The platform is open source, and customers or contributors must be able to add a connector without changing the core ingestion pipeline. Each connector provides source item identity, revisions, an incremental cursor, deletion signals, canonical source links, attachments, and normalized content. Source-specific extraction and chunking remain inside the connector or its configured processors.
