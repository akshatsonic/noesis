# Preserve source context in extraction chunks

Treat a Slack thread as one logical extraction unit, including message authors and source links. If it exceeds processing limits, split it into linked chunks that retain thread identity, authors, and timestamps. Parse a supported attachment or document with Docling as its own source item linked to its parent thread or page, and retain canonical links to both. Document chunking should preserve structure such as sections and tables. This keeps extracted claims traceable to the material and conversation that supports them.
