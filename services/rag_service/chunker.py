"""Stage 1: Boilerplate filtering and provenance-preserving semantic chunking."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

NOISE_PATTERNS = [
    re.compile(r"^reprint\s+\d{4}-\d{2}$", re.IGNORECASE),
    re.compile(r"^\d{1,3}$"),  # standalone page numbers
    re.compile(r"^chapter\s*\d*$", re.IGNORECASE),
]


def clean_text(raw: str) -> str:
    """Normalize whitespace and strip boilerplate headers/footers."""
    lines = [ln.strip() for ln in (raw or "").splitlines() if ln.strip()]
    kept = [ln for ln in lines if not any(p.match(ln) for p in NOISE_PATTERNS)]
    return " ".join(" ".join(kept).split())


@dataclass
class RAGChunk:
    chunk_id: str
    text: str
    class_grade: int
    subject: str
    language: str
    chapter_id: str
    chapter_code: str
    chapter_title: str
    page_number: int
    element_type: str
    primary_element_id: str


def build_chunks_from_elements(
    elements: list[dict[str, Any]],
    max_chars: int = 800,
    min_chars: int = 25,
) -> list[RAGChunk]:
    """Merge short adjacent blocks on the same page into coherent chunks with provenance."""
    if not elements:
        return []

    # Group by (chapter_id, page_number) preserving reading order
    grouped: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for el in elements:
        key = (str(el["chapter_id"]), int(el["page_number"]))
        grouped.setdefault(key, []).append(el)

    chunks: list[RAGChunk] = []
    for (chapter_id, page_no), page_els in grouped.items():
        buf_text: list[str] = []
        buf_first: dict[str, Any] | None = None
        chunk_idx = 0

        def _flush() -> None:
            nonlocal chunk_idx, buf_text, buf_first
            if not buf_text or buf_first is None:
                buf_text = []
                buf_first = None
                return
            combined = " ".join(buf_text).strip()
            if len(combined) >= min_chars:
                chunk_idx += 1
                chunks.append(
                    RAGChunk(
                        chunk_id=f"{chapter_id}:p{page_no}:c{chunk_idx}",
                        text=combined,
                        class_grade=int(buf_first["class_grade"]),
                        subject=str(buf_first["subject"]).lower(),
                        language=str(buf_first.get("language", "en")),
                        chapter_id=chapter_id,
                        chapter_code=str(buf_first.get("chapter_code", "")),
                        chapter_title=str(buf_first.get("chapter_title", "")),
                        page_number=page_no,
                        element_type=str(buf_first.get("element_type", "paragraph")),
                        primary_element_id=str(buf_first["element_id"]),
                    )
                )
            buf_text = []
            buf_first = None

        for el in page_els:
            cleaned = clean_text(el.get("content_text") or "")
            if len(cleaned) < 10:
                continue
            current_len = sum(len(t) for t in buf_text)
            if buf_text and (current_len + len(cleaned) + 1 > max_chars):
                _flush()
            if buf_first is None:
                buf_first = el
            buf_text.append(cleaned)

        _flush()

    return chunks
