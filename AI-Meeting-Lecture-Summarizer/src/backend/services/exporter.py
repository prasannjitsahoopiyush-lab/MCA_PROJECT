"""Summary export service for PDF (.pdf), Word (.docx), Text (.txt), Markdown (.md), and JSON (.json)."""

from __future__ import annotations

import io
import json
import re
import textwrap
from typing import Any

from docx import Document as DocxDocument
from docx.shared import Pt, RGBColor


def sanitize_download_basename(title: str) -> str:
    """Produce a safe ASCII-friendly filename stem for Content-Disposition headers."""
    cleaned = re.sub(r"[^\w\- ]", "", title or "summary").strip()
    cleaned = re.sub(r"\s+", "-", cleaned)
    return (cleaned[:60] or "summary").lower()


def export_summary_content(summary_doc: dict[str, Any], export_format: str) -> tuple[bytes, str, str]:
    """Return (content_bytes, media_type, file_extension) for the requested format."""
    fmt = export_format.lower().strip()

    if fmt == "pdf":
        return _format_pdf(summary_doc), "application/pdf", "pdf"

    if fmt in ("docx", "doc"):
        return (
            _format_docx(summary_doc),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "docx",
        )

    if fmt == "json":
        payload = {
            "id": str(summary_doc["_id"]),
            "title": summary_doc.get("title", ""),
            "source_filename": summary_doc.get("source_filename", ""),
            "content_type": summary_doc.get("content_type", ""),
            "summary_length": summary_doc.get("summary_length", ""),
            "executive_summary": summary_doc.get("executive_summary", ""),
            "key_points": summary_doc.get("key_points", []),
            "action_items": summary_doc.get("action_items", []),
            "lecture_notes": summary_doc.get("lecture_notes", ""),
            "meeting_minutes": summary_doc.get("meeting_minutes", {}),
            "important_questions": summary_doc.get("important_questions", []),
            "keywords": summary_doc.get("keywords", []),
            "ai_provider": summary_doc.get("ai_provider", ""),
            "ai_model": summary_doc.get("ai_model", ""),
            "created_at": (
                summary_doc["created_at"].isoformat()
                if summary_doc.get("created_at")
                else ""
            ),
        }
        return (
            json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"),
            "application/json",
            "json",
        )

    if fmt == "txt":
        return _format_plain_text(summary_doc).encode("utf-8"), "text/plain; charset=utf-8", "txt"

    return _format_markdown(summary_doc).encode("utf-8"), "text/markdown; charset=utf-8", "md"


# ---------------------------------------------------------------------------
# Markdown & Plain Text Export
# ---------------------------------------------------------------------------

def _format_markdown(doc: dict[str, Any]) -> str:
    lines: list[str] = [
        f"# {doc.get('title', 'Summary')}",
        "",
        f"- **Source:** {doc.get('source_filename', 'Unknown')}",
        f"- **Type:** {doc.get('content_type', '').title()}",
        f"- **Length:** {doc.get('summary_length', '').title()}",
        f"- **AI Model:** {doc.get('ai_provider', '')} / {doc.get('ai_model', '')}",
        "",
        "## Executive Summary",
        "",
        doc.get("executive_summary", ""),
        "",
    ]

    key_points = doc.get("key_points", [])
    if key_points:
        lines.extend(["## Key Points", ""])
        for point in key_points:
            lines.append(f"- {point}")
        lines.append("")

    action_items = doc.get("action_items", [])
    if action_items:
        lines.extend(
            [
                "## Action Items",
                "",
                "| Task | Owner | Due Date | Priority |",
                "| --- | --- | --- | --- |",
            ]
        )
        for item in action_items:
            task = str(item.get("task", "")).replace("|", "\\|").replace("\n", " ")
            owner = str(item.get("owner", "Unassigned")).replace("|", "\\|").replace("\n", " ")
            due = str(item.get("due_date", "Not specified")).replace("|", "\\|").replace("\n", " ")
            priority = str(item.get("priority", "Medium")).replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {task} | {owner} | {due} | {priority} |")
        lines.append("")

    lecture_notes = (doc.get("lecture_notes") or "").strip()
    if lecture_notes:
        lines.extend(["## Lecture Notes", "", lecture_notes, ""])

    minutes = doc.get("meeting_minutes") or {}
    if any(minutes.get(k) for k in ("agenda", "decisions", "discussion_highlights")):
        lines.extend(["## Meeting Minutes", ""])
        if minutes.get("agenda"):
            lines.append("### Agenda")
            lines.extend(f"- {a}" for a in minutes["agenda"])
            lines.append("")
        if minutes.get("decisions"):
            lines.append("### Decisions")
            lines.extend(f"- {d}" for d in minutes["decisions"])
            lines.append("")
        if minutes.get("discussion_highlights"):
            lines.append("### Discussion Highlights")
            lines.extend(f"- {h}" for h in minutes["discussion_highlights"])
            lines.append("")

    questions = doc.get("important_questions", [])
    if questions:
        lines.extend(["## Important Questions", ""])
        for idx, q in enumerate(questions, start=1):
            lines.append(f"{idx}. {q}")
        lines.append("")

    keywords = doc.get("keywords", [])
    if keywords:
        lines.extend(["## Keywords", "", ", ".join(keywords), ""])

    return "\n".join(lines).strip() + "\n"


def _format_plain_text(doc: dict[str, Any]) -> str:
    md = _format_markdown(doc)
    text = re.sub(r"^#{1,6}\s+", "", md, flags=re.MULTILINE)
    text = text.replace("**", "")
    return text


# ---------------------------------------------------------------------------
# Word (.docx) Export using python-docx
# ---------------------------------------------------------------------------

def _format_docx(doc: dict[str, Any]) -> bytes:
    word_doc = DocxDocument()

    # Title
    title_para = word_doc.add_heading(doc.get("title", "Summary"), level=0)
    for run in title_para.runs:
        run.font.color.rgb = RGBColor(0x1E, 0x29, 0x3B)

    # Metadata line
    meta_para = word_doc.add_paragraph()
    meta_items = [
        ("Source: ", doc.get("source_filename", "Unknown")),
        ("   |   Type: ", str(doc.get("content_type", "")).title()),
        ("   |   Length: ", str(doc.get("summary_length", "")).title()),
        ("   |   AI: ", f"{doc.get('ai_provider', '')} / {doc.get('ai_model', '')}"),
    ]
    for label, value in meta_items:
        lbl_run = meta_para.add_run(label)
        lbl_run.bold = True
        lbl_run.font.size = Pt(9.5)
        lbl_run.font.color.rgb = RGBColor(0x47, 0x55, 0x69)
        val_run = meta_para.add_run(value)
        val_run.font.size = Pt(9.5)
        val_run.font.color.rgb = RGBColor(0x33, 0x41, 0x55)

    # Executive Summary
    word_doc.add_heading("Executive Summary", level=1)
    for block in (doc.get("executive_summary") or "").split("\n\n"):
        if block.strip():
            word_doc.add_paragraph(block.strip())

    # Key Points
    key_points = doc.get("key_points") or []
    if key_points:
        word_doc.add_heading("Key Points", level=1)
        for point in key_points:
            word_doc.add_paragraph(str(point), style="List Bullet")

    # Action Items Table
    action_items = doc.get("action_items") or []
    if action_items:
        word_doc.add_heading("Action Items", level=1)
        table = word_doc.add_table(rows=1, cols=4)
        table.style = "Table Grid"
        headers = ["Task", "Owner", "Due Date", "Priority"]
        hdr_cells = table.rows[0].cells
        for idx, text in enumerate(headers):
            hdr_cells[idx].text = text
            for para in hdr_cells[idx].paragraphs:
                for run in para.runs:
                    run.bold = True
        for item in action_items:
            row_cells = table.add_row().cells
            row_cells[0].text = str(item.get("task", ""))
            row_cells[1].text = str(item.get("owner", "Unassigned"))
            row_cells[2].text = str(item.get("due_date", "Not specified"))
            row_cells[3].text = str(item.get("priority", "Medium"))

    # Lecture Notes
    lecture_notes = (doc.get("lecture_notes") or "").strip()
    if lecture_notes:
        word_doc.add_heading("Lecture Notes", level=1)
        for line in lecture_notes.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("### "):
                word_doc.add_heading(stripped[4:].strip(), level=3)
            elif stripped.startswith("## "):
                word_doc.add_heading(stripped[3:].strip(), level=2)
            elif stripped.startswith("# "):
                word_doc.add_heading(stripped[2:].strip(), level=2)
            elif stripped.startswith(("- ", "* ")):
                word_doc.add_paragraph(stripped[2:].strip(), style="List Bullet")
            else:
                word_doc.add_paragraph(stripped.replace("**", ""))

    # Meeting Minutes
    minutes = doc.get("meeting_minutes") or {}
    if any(minutes.get(k) for k in ("agenda", "decisions", "discussion_highlights")):
        word_doc.add_heading("Meeting Minutes", level=1)
        for label, key in (
            ("Agenda", "agenda"),
            ("Decisions", "decisions"),
            ("Discussion Highlights", "discussion_highlights"),
        ):
            entries = minutes.get(key) or []
            if entries:
                word_doc.add_heading(label, level=2)
                for entry in entries:
                    word_doc.add_paragraph(str(entry), style="List Bullet")

    # Important Questions
    questions = doc.get("important_questions") or []
    if questions:
        word_doc.add_heading("Important Questions", level=1)
        for q in questions:
            word_doc.add_paragraph(str(q), style="List Number")

    # Keywords
    keywords = doc.get("keywords") or []
    if keywords:
        word_doc.add_heading("Keywords", level=1)
        word_doc.add_paragraph(", ".join(str(k) for k in keywords))

    buffer = io.BytesIO()
    word_doc.save(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Pure-Python PDF 1.4 Generator (zero external dependencies)
# ---------------------------------------------------------------------------

def _pdf_safe_text(text: str) -> str:
    """Convert Unicode text to WinAnsi/Latin-1 safe characters and escape PDF literal parens."""
    replacements = {
        "\u2013": "-",
        "\u2014": "--",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "*",
        "\u2026": "...",
        "\u00a0": " ",
        "\u2192": "->",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    # Encode to latin-1 replacing unsupported glyphs gracefully
    safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_pdf_lines(doc: dict[str, Any]) -> list[tuple[str, str, int, int]]:
    """Return ordered list of (font_key, text, font_size, extra_gap_after)."""
    # font_key: 'F2' = Helvetica-Bold, 'F1' = Helvetica
    entries: list[tuple[str, str, int, int]] = []

    def add_wrapped(font: str, size: int, text: str, width: int, indent: str = "", gap: int = 2) -> None:
        cleaned = text.strip()
        if not cleaned:
            return
        for raw_para in cleaned.splitlines():
            p = raw_para.strip()
            if not p:
                entries.append((font, "", size, 4))
                continue
            wrapped = textwrap.wrap(
                p,
                width=width,
                initial_indent=indent,
                subsequent_indent=" " * len(indent),
                break_long_words=True,
                break_on_hyphens=True,
            ) or [p]
            for line in wrapped:
                entries.append((font, line, size, 0))
            if gap:
                entries[-1] = (entries[-1][0], entries[-1][1], entries[-1][2], gap)

    # Title
    add_wrapped("F2", 18, str(doc.get("title", "Summary")), width=52, gap=6)

    # Metadata
    meta = (
        f"Source: {doc.get('source_filename', 'Unknown')}  |  "
        f"Type: {str(doc.get('content_type', '')).title()}  |  "
        f"Length: {str(doc.get('summary_length', '')).title()}  |  "
        f"AI: {doc.get('ai_provider', '')}/{doc.get('ai_model', '')}"
    )
    add_wrapped("F1", 9, meta, width=102, gap=10)

    def add_heading(title: str) -> None:
        entries.append(("F2", title, 13, 4))

    # Executive Summary
    add_heading("Executive Summary")
    add_wrapped("F1", 10, str(doc.get("executive_summary", "")), width=90, gap=8)

    # Key Points
    key_points = doc.get("key_points") or []
    if key_points:
        add_heading("Key Points")
        for pt in key_points:
            add_wrapped("F1", 10, str(pt), width=86, indent="- ", gap=2)
        entries.append(("F1", "", 10, 6))

    # Action Items
    action_items = doc.get("action_items") or []
    if action_items:
        add_heading("Action Items")
        for item in action_items:
            line = (
                f"[{item.get('priority', 'Medium')}] {item.get('task', '')} "
                f"(Owner: {item.get('owner', 'Unassigned')} | Due: {item.get('due_date', 'Not specified')})"
            )
            add_wrapped("F1", 10, line, width=86, indent="- ", gap=3)
        entries.append(("F1", "", 10, 6))

    # Lecture Notes
    lecture_notes = (doc.get("lecture_notes") or "").strip()
    if lecture_notes:
        add_heading("Lecture Notes")
        for raw_line in lecture_notes.splitlines():
            s = raw_line.strip()
            if not s:
                continue
            if s.startswith(("# ", "## ", "### ")):
                add_wrapped("F2", 11, re.sub(r"^#{1,3}\s+", "", s), width=80, gap=2)
            elif s.startswith(("- ", "* ")):
                add_wrapped("F1", 10, s[2:].replace("**", ""), width=86, indent="- ", gap=2)
            else:
                add_wrapped("F1", 10, s.replace("**", ""), width=90, gap=2)
        entries.append(("F1", "", 10, 6))

    # Meeting Minutes
    minutes = doc.get("meeting_minutes") or {}
    if any(minutes.get(k) for k in ("agenda", "decisions", "discussion_highlights")):
        add_heading("Meeting Minutes")
        for label, key in (
            ("Agenda", "agenda"),
            ("Decisions", "decisions"),
            ("Discussion Highlights", "discussion_highlights"),
        ):
            items = minutes.get(key) or []
            if items:
                entries.append(("F2", label, 11, 2))
                for entry in items:
                    add_wrapped("F1", 10, str(entry), width=86, indent="- ", gap=2)
                entries.append(("F1", "", 10, 3))

    # Important Questions
    questions = doc.get("important_questions") or []
    if questions:
        add_heading("Important Questions")
        for idx, q in enumerate(questions, start=1):
            add_wrapped("F1", 10, str(q), width=85, indent=f"{idx}. ", gap=2)
        entries.append(("F1", "", 10, 6))

    # Keywords
    keywords = doc.get("keywords") or []
    if keywords:
        add_heading("Keywords")
        add_wrapped("F1", 10, ", ".join(str(k) for k in keywords), width=90, gap=4)

    return entries


def _format_pdf(doc: dict[str, Any]) -> bytes:
    """Render structured summary content into a valid multi-page US Letter PDF."""
    page_w, page_h = 612, 792
    margin_x, top_y, bottom_y = 54, 742, 54

    lines = _build_pdf_lines(doc)
    pages_streams: list[str] = []
    current_cmds: list[str] = []
    y = top_y

    for font, text, size, gap_after in lines:
        line_step = size + 4
        if y - line_step < bottom_y:
            pages_streams.append("\n".join(current_cmds))
            current_cmds = []
            y = top_y
        if text:
            current_cmds.append(
                f"BT /{font} {size} Tf 1 0 0 1 {margin_x} {y} Tm ({_pdf_safe_text(text)}) Tj ET"
            )
        y -= line_step + gap_after

    if current_cmds or not pages_streams:
        pages_streams.append("\n".join(current_cmds))

    # Assemble PDF objects
    # 1: Catalog, 2: Pages, 3: Helvetica, 4: Helvetica-Bold, then (Page, Content) pairs
    objects: list[bytes] = []
    num_pages = len(pages_streams)
    page_obj_ids = [5 + i * 2 for i in range(num_pages)]

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids_str}] /Count {num_pages} >>".encode("ascii"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")

    for i, stream_text in enumerate(pages_streams):
        content_obj_id = 6 + i * 2
        page_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_w} {page_h}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {content_obj_id} 0 R >>"
        )
        objects.append(page_dict.encode("ascii"))
        stream_bytes = stream_text.encode("latin-1", errors="replace")
        content_obj = (
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream"
        )
        objects.append(content_obj)

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for obj_id, obj_bytes in enumerate(objects, start=1):
        offsets.append(buf.tell())
        buf.write(f"{obj_id} 0 obj\n".encode("ascii"))
        buf.write(obj_bytes)
        buf.write(b"\nendobj\n")

    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))

    buf.write(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return buf.getvalue()

