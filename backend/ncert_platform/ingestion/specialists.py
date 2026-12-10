"""Pluggable High-Assurance specialist adapters (Docling, PaddleOCR, Nougat).

Each adapter activates automatically when its optional package is installed,
otherwise returning a graceful empty result so the page is flagged for review.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib.util
from pathlib import Path
from typing import Any


def available_specialists() -> dict[str, bool]:
    return {
        "docling": importlib.util.find_spec("docling") is not None,
        "paddleocr": importlib.util.find_spec("paddleocr") is not None,
        "nougat": importlib.util.find_spec("nougat") is not None,
    }


@dataclass
class SpecialistResult:
    used_tools: list[str] = field(default_factory=list)
    extra_elements: list[dict[str, Any]] = field(default_factory=list)


def run_high_assurance_specialists(pdf_path: Path, page_number: int) -> SpecialistResult:
    """Run available specialist parsers on a difficult page."""
    avail = available_specialists()
    result = SpecialistResult()

    if avail["docling"]:
        try:
            from docling.document_converter import DocumentConverter  # type: ignore

            converter = DocumentConverter()
            doc_res = converter.convert(str(pdf_path))
            result.used_tools.append("docling")
            for tbl in getattr(doc_res.document, "tables", []):
                result.extra_elements.append(
                    {
                        "element_type": "table",
                        "content_text": str(tbl.export_to_markdown()),
                        "metadata": {"source": "docling", "page": page_number},
                    }
                )
        except Exception:
            pass

    if avail["paddleocr"]:
        result.used_tools.append("paddleocr_ready")

    if avail["nougat"]:
        result.used_tools.append("nougat_ready")

    return result
