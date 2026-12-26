"""Normalize tenant-uploaded documents into cited source passages."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZipFile

from docx import Document
from pypdf import PdfReader

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_TEXT_CHARS = 180_000
MAX_LINES = 200
MAX_PDF_PAGES = 100


@dataclass(frozen=True)
class ParsedDocument:
    lines: tuple[str, ...]
    pages: tuple[int | None, ...]
    media_type: str

    @property
    def content(self):
        return '\n'.join(self.lines)


def parse_document(filename: str, data: bytes) -> ParsedDocument:
    """Extract text and keep a page number for each normalized evidence passage."""
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise ValueError('Choose a non-empty document no larger than 10 MB.')
    extension = Path(filename).suffix.lower()
    portions: list[tuple[int | None, str]] = []
    if extension == '.pdf':
        if not data.startswith(b'%PDF-'):
            raise ValueError('This file is not a PDF.')
        try:
            reader = PdfReader(BytesIO(data), strict=True)
            if reader.is_encrypted:
                raise ValueError('Unlock the PDF before uploading it.')
            if len(reader.pages) > MAX_PDF_PAGES:
                raise ValueError('PDFs can have at most 100 pages.')
            portions = [(number, page.extract_text() or '')
                        for number, page in enumerate(reader.pages, 1)]
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError('Could not read the PDF. Check that it is a valid text PDF.') from exc
        media_type = 'application/pdf'
    elif extension == '.docx':
        try:
            with ZipFile(BytesIO(data)) as archive:
                files = archive.infolist()
                if (len(files) > 1_000 or sum(info.file_size for info in files) > 30 * 1024 * 1024
                        or 'word/document.xml' not in archive.namelist()):
                    raise ValueError('This DOCX is too large or invalid.')
            document = Document(BytesIO(data))
            for block in document.iter_inner_content():
                if hasattr(block, 'rows'):
                    portions.extend((None, ' | '.join(cell.text for cell in row.cells))
                                    for row in block.rows)
                else:
                    portions.append((None, block.text))
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError('Could not read the DOCX file.') from exc
        media_type = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    elif extension in ('.txt', '.md'):
        try:
            portions = [(None, data.decode('utf-8-sig'))]
        except UnicodeDecodeError as exc:
            raise ValueError('Text documents must be UTF-8 encoded.') from exc
        media_type = 'text/markdown' if extension == '.md' else 'text/plain'
    else:
        raise ValueError('Upload a PDF, DOCX, Markdown, or UTF-8 text file.')

    lines: list[str] = []
    pages: list[int | None] = []
    length = 0

    def append(page, passage):
        nonlocal length
        lines.append(passage)
        pages.append(page)
        length += len(passage)
        if length > MAX_TEXT_CHARS or len(lines) > MAX_LINES:
            raise ValueError('The extracted document is too long to index (200 passages maximum).')

    for page, text in portions:
        words: list[str] = []
        size = 0

        def flush():
            nonlocal size
            if words:
                append(page, ' '.join(words))
                words.clear()
                size = 0

        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                flush()
                continue
            structured = bool(re.match(r'^[\w -]{1,60}:\s+\S', line))
            if structured or line.startswith('#'):
                flush()
            for start in range(0, len(line), 1_200):
                part = line[start:start + 1_200]
                if size + len(part) + 1 > 1_200:
                    flush()
                words.append(part)
                size += len(part) + 1
            if structured or line.startswith('#'):
                flush()
        flush()
    if not lines:
        raise ValueError('No selectable text was found. Scanned PDFs need OCR before upload.')
    return ParsedDocument(tuple(lines), tuple(pages), media_type)
