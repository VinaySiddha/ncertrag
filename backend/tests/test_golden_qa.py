import json
from pathlib import Path
import pytest

from ncert_platform.core.auth import hash_password, verify_password
from ncert_platform.core.storage import ObjectStorage
from ncert_platform.ingestion.extractor import extract_chapter_pdf
from ncert_platform.planning.renderer import render_lesson_docx, render_lesson_pdf
from tests.test_planning import _sample_plan


def test_golden_eemm101_benchmark(tmp_path: Path):
    manifest_path = Path("backend/tests/golden_pages/eemm101_manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    pdf = Path(manifest["pdf_path"])
    if not pdf.exists():
        pytest.skip("Golden PDF not present locally")

    storage = ObjectStorage(backend="local", local_root=tmp_path)
    pages = extract_chapter_pdf(pdf, storage=storage, asset_prefix="golden/eemm101", dpi=100)

    assert len(pages) == manifest["expected_page_count"]
    total_elements = sum(len(p.elements) for p in pages)
    assert total_elements >= manifest["min_total_elements"]
    page1_text = " ".join(" ".join(e.content_text or "" for e in pages[0].elements).split())
    for substr in manifest["page_1_required_substrings"]:
        assert substr.lower() in page1_text.lower()


def test_pdf_and_docx_exporters():
    plan_dict = _sample_plan().model_dump()
    pdf_bytes = render_lesson_pdf(plan_dict)
    docx_bytes = render_lesson_docx(plan_dict)
    assert pdf_bytes.startswith(b"%PDF")
    assert len(docx_bytes) > 1000


def test_password_hashing():
    hashed = hash_password("SecretPass123!")
    assert verify_password("SecretPass123!", hashed) is True
    assert verify_password("WrongPass", hashed) is False
