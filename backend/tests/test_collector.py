from pathlib import Path
import pytest

from ncert_platform.ingestion.collector import infer_language, parse_chapter_filename, scan_local_ncert


def test_parse_chapter_filename():
    assert parse_chapter_filename(Path("eesa101.pdf")) == ("eesa1", 1, False)
    assert parse_chapter_filename(Path("eesa1ps.pdf")) == ("eesa1", None, True)
    assert parse_chapter_filename(Path("eemm112.pdf")) == ("eemm1", 12, False)


def test_infer_language():
    assert infer_language("Mathematics", "Maths Mela", "eemm1") == "en"
    assert infer_language("Hindi", "Veena", "ehvn1") == "hi"
    assert infer_language("Urdu", "Sitar", "eust1") == "ur"


def test_scan_local_ncert_class5():
    ncert_root = Path("NCERT")
    if not (ncert_root / "Class_5").exists():
        pytest.skip("NCERT/Class_5 not present locally")
    books = scan_local_ncert(ncert_root, only_language="en")
    class5_books = [b for b in books if b.class_grade == 5]
    assert len(class5_books) >= 1
    assert all(b.language == "en" for b in class5_books)
    assert all(len(b.chapters) > 0 for b in class5_books)
