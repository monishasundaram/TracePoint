from __future__ import annotations

from pathlib import Path

from app.processors.common import (
    ChunkBuilder, ProcessingError, ProcessingResult, ProcessorContext, absent, clean_text,
    parse_pdf_date, present,
)

_MAX_PAGES = 2000
_MAX_PART_CHARS = 4000
_META_KEYS = [
    ("format", "version"), ("title", "title"), ("author", "author"), ("subject", "subject"),
    ("keywords", "keywords"), ("creator", "creator"), ("producer", "producer"),
    ("creationDate", "creation_date"), ("modDate", "modification_date"), ("trapped", "trapped"),
]


def _load_pymupdf():
    try:
        import pymupdf  # PyMuPDF >= 1.24.3
        return pymupdf
    except ImportError:
        try:
            import fitz  # older PyMuPDF
            return fitz
        except ImportError:
            raise ProcessingError(
                "PROCESSOR_UNAVAILABLE", "PyMuPDF is not installed on the server", unsupported=True
            )


def _split(text: str):
    if len(text) <= _MAX_PART_CHARS:
        yield text
        return
    part: list[str] = []
    size = 0
    for line in text.splitlines(keepends=True):
        if size + len(line) > _MAX_PART_CHARS and part:
            yield "".join(part)
            part, size = [], 0
        part.append(line)
        size += len(line)
    if part:
        yield "".join(part)


class PdfProcessor:
    name = "pdf"
    version = "1"

    def process(self, path: Path, ctx: ProcessorContext) -> ProcessingResult:
        pymupdf = _load_pymupdf()
        result = ProcessingResult()
        builder = ChunkBuilder()
        ns = "pdf"

        try:
            doc = pymupdf.open(str(path), filetype="pdf")
        except Exception as exc:
            raise ProcessingError("CORRUPT_FILE", f"The PDF could not be opened ({type(exc).__name__})")

        with doc:
            if doc.needs_pass:
                raise ProcessingError(
                    "ENCRYPTED_PDF",
                    "The PDF is password-protected. Text and properties cannot be extracted without the password.",
                    unsupported=True,
                )
            if not getattr(doc, "is_pdf", True):
                raise ProcessingError("CORRUPT_FILE", "The file is not a valid PDF document")
            if doc.page_count == 0:  # PyMuPDF's repair mode can "open" garbage as an empty document
                raise ProcessingError("CORRUPT_FILE", "The PDF contains no readable pages")

            raw_meta = doc.metadata or {}
            for src_key, out_key in _META_KEYS:
                value = raw_meta.get(src_key)
                if not value:
                    result.metadata.append(absent(ns, out_key, "not set in the document properties"))
                elif out_key.endswith("_date"):
                    parsed = parse_pdf_date(value)
                    result.metadata.append(present(ns, out_key, parsed or {"raw": value, "iso": None}))
                else:
                    result.metadata.append(present(ns, out_key, value))

            page_count = doc.page_count
            pages_to_read = min(page_count, _MAX_PAGES)
            no_text_pages: list[int] = []
            failed_pages: list[int] = []
            for index in range(pages_to_read):
                number = index + 1
                try:
                    text = doc.load_page(index).get_text("text")
                except Exception:
                    failed_pages.append(number)
                    continue
                if not text.strip():
                    no_text_pages.append(number)
                    continue
                for part_no, part in enumerate(_split(clean_text(text)), start=1):
                    builder.add({"page": number, "part": part_no}, part)

            try:
                embedded = doc.embfile_count()
            except Exception:
                embedded = None
            result.metadata += [
                present(ns, "page_count", page_count),
                present(ns, "encrypted", bool(doc.is_encrypted)),
                present(ns, "pages_without_text", no_text_pages[:100]),
                present(ns, "pages_unreadable", failed_pages[:100]),
            ]
            result.metadata.append(
                present(ns, "embedded_files", embedded) if embedded is not None
                else absent(ns, "embedded_files", "could not be determined")
            )

        if page_count > _MAX_PAGES:
            result.warnings.append(f"Only the first {_MAX_PAGES} of {page_count} pages were processed.")
        if no_text_pages:
            result.warnings.append(
                f"{len(no_text_pages)} page(s) have no extractable text (possibly scanned images). "
                "OCR is not supported, so their content is not searchable."
            )
        if failed_pages:
            result.warnings.append(f"{len(failed_pages)} page(s) could not be read.")
        builder.finish(result, ns)
        result.summary = {"pages": page_count, "chunks": len(result.chunks)}
        return result