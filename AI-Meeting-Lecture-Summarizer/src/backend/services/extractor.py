"""Document text extraction service for PDF, DOCX, and TXT files."""

from __future__ import annotations

import zipfile
from pathlib import Path

from docx import Document as DocxDocument
from fastapi import HTTPException, status
from pypdf import PdfReader
from pypdf.errors import PdfReadError

MAX_PDF_PAGES = 500
MAX_DOCX_ENTRIES = 2000
MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MiB zip-bomb guard


def extract_text_from_document(file_path: Path, extension: str) -> str:
    """Extract readable plain text from a validated PDF, DOCX, or TXT file."""
    ext = extension.lower()
    if ext == ".pdf":
        text = _extract_pdf(file_path)
    elif ext == ".docx":
        text = _extract_docx(file_path)
    elif ext == ".txt":
        text = _extract_txt(file_path)
    else:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Text extraction is not supported for '{ext}' files.",
        )

    cleaned = text.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "No readable text could be extracted from this document. "
                "If this is a scanned image PDF, please upload a text-based PDF or DOCX."
            ),
        )
    return cleaned


def _extract_pdf(file_path: Path) -> str:
    try:
        reader = PdfReader(str(file_path))
        if reader.is_encrypted:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Encrypted or password-protected PDFs are not supported.",
            )
        pages: list[str] = []
        for page in reader.pages[:MAX_PDF_PAGES]:
            page_text = page.extract_text() or ""
            if page_text.strip():
                pages.append(page_text.strip())
        return "\n\n".join(pages)
    except HTTPException:
        raise
    except (PdfReadError, Exception) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unable to parse PDF file. It may be corrupted or unsupported.",
        ) from exc


def _verify_docx_archive_safety(file_path: Path) -> None:
    """Reject ZIP bombs or suspiciously huge uncompressed DOCX archives before parsing XML."""
    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_DOCX_ENTRIES:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="DOCX archive exceeds safe entry limit.",
                )
            total_uncompressed = sum(max(0, info.file_size) for info in infos)
            if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail="DOCX uncompressed content exceeds safe size limit.",
                )
    except HTTPException:
        raise
    except zipfile.BadZipFile as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unable to parse DOCX archive. It may be corrupted.",
        ) from exc


def _extract_docx(file_path: Path) -> str:
    _verify_docx_archive_safety(file_path)
    try:
        doc = DocxDocument(str(file_path))
        parts: list[str] = []
        for paragraph in doc.paragraphs:
            text = paragraph.text.strip()
            if text:
                parts.append(text)
        # Also extract text from tables
        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        return "\n\n".join(parts)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unable to parse DOCX file. It may be corrupted or unsupported.",
        ) from exc


def _extract_txt(file_path: Path) -> str:
    raw = file_path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail="Unable to decode text file encoding. Please save it as UTF-8.",
    )
