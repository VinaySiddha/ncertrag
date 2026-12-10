from pathlib import Path
import pytest

from ncert_platform.core.storage import ObjectStorage
from ncert_platform.ingestion.extractor import extract_chapter_pdf


def test_extract_class5_math_chapter(tmp_path: Path):
    pdf = Path("NCERT/Class_5/Mathematics/Math-Mela/eemm101.pdf")
    if not pdf.exists():
        pytest.skip("Class 5 Math-Mela chapter 1 not present locally")

    storage = ObjectStorage(backend="local", local_root=tmp_path)
    pages = extract_chapter_pdf(pdf, storage=storage, asset_prefix="test/eemm101", dpi=100)

    assert len(pages) > 0
    first = pages[0]
    assert storage.object_exists(first.page_image_key)
    assert len(first.elements) > 0
    assert 0.0 <= first.qa_score <= 1.0
    assert first.verification_status in {"verified", "needs_review"}
