"""Document processors: pure functions of (bytes, MIME type) -> derived text.

A processor never touches the database or the content store; the worker
feeds it bytes and persists what it returns. That keeps processors trivially
idempotent — the same input always yields the same representation.
"""

import io
from typing import Protocol


class DocumentProcessor(Protocol):
    kind: str  # job kind, e.g. "extract_text"
    representation: str  # representation kind it writes, e.g. "text"
    version: str  # bump when output for the same bytes would change

    def supports(self, mime_type: str) -> bool: ...

    def process(self, data: bytes, mime_type: str) -> str: ...


def base_mime(mime_type: str) -> str:
    """'Text/Plain; charset=utf-8' -> 'text/plain'."""
    return mime_type.split(";", 1)[0].strip().lower()


class ExtractText:
    kind = "extract_text"
    representation = "text"
    version = "1"

    _SUPPORTED = ("text/plain", "application/pdf")

    def supports(self, mime_type: str) -> bool:
        return base_mime(mime_type) in self._SUPPORTED

    def process(self, data: bytes, mime_type: str) -> str:
        if base_mime(mime_type) == "application/pdf":
            text = self._pdf_text(data)
        else:
            text = data.decode("utf-8", errors="replace")
        # PostgreSQL text cannot hold NUL, and malformed PDF font maps can
        # yield lone surrogates the driver cannot encode; drop/replace both
        return text.replace("\x00", "").encode("utf-8", "replace").decode("utf-8")

    @staticmethod
    def _pdf_text(data: bytes) -> str:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        # A page with no text layer (e.g. a scan) extracts as "" — a valid
        # result, not an error; OCR is out of scope (V0.5a spec non-goals).
        return "\n".join(page.extract_text() or "" for page in reader.pages).strip()


def default_registry() -> dict[str, DocumentProcessor]:
    processors: list[DocumentProcessor] = [ExtractText()]
    return {p.kind: p for p in processors}
