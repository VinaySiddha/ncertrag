"""Phase 1 Ingestion Collector: scans local NCERT downloads (from ncert_platform.py),
computes SHA-256 checksums, extracts page counts, and catalogues them in PostgreSQL.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import fitz  # PyMuPDF
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.core.storage import ObjectStorage
from ncert_platform.db.base import AsyncSessionLocal
from ncert_platform.db.models import Chapter, LicensingRecord, Textbook, TextbookEdition

CHAPTER_RE = re.compile(r"^([a-z]{4}\d)(ps|\d{2})\.pdf$", re.IGNORECASE)


@dataclass(frozen=True)
class DiscoveredChapter:
    path: Path
    code: str
    book_code: str
    chapter_number: int | None
    is_prelims: bool
    page_count: int
    sha256: str


@dataclass(frozen=True)
class DiscoveredBook:
    class_grade: int
    subject: str
    title: str
    book_code: str
    language: str
    zip_path: Path | None
    zip_sha256: str | None
    chapters: list[DiscoveredChapter]


def compute_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def infer_language(subject: str, title: str, book_code: str) -> str:
    s_lower = subject.lower()
    if s_lower == "hindi":
        return "hi"
    if s_lower == "urdu":
        return "ur"
    if s_lower == "sanskrit":
        return "sa"
    if "(hindi)" in title.lower():
        return "hi"
    if book_code.lower().startswith("h"):
        return "hi"
    return "en"


def parse_chapter_filename(pdf_path: Path) -> tuple[str, int | None, bool]:
    match = CHAPTER_RE.match(pdf_path.name)
    if not match:
        return pdf_path.stem[:16], None, False
    book_code, suffix = match.group(1).lower(), match.group(2).lower()
    if suffix == "ps":
        return book_code, None, True
    return book_code, int(suffix), False


def scan_local_ncert(root: Path, only_language: str | None = "en") -> list[DiscoveredBook]:
    """Walk NCERT/Class_<n>/<Subject>/<Book>/ and return structured book metadata."""
    books: list[DiscoveredBook] = []
    if not root.exists():
        return books

    for class_dir in sorted(root.glob("Class_*")):
        if not class_dir.is_dir():
            continue
        try:
            class_grade = int(class_dir.name.split("_", 1)[1])
        except (IndexError, ValueError):
            continue

        for subject_dir in sorted(class_dir.iterdir()):
            if not subject_dir.is_dir():
                continue
            subject = subject_dir.name

            for book_dir in sorted(subject_dir.iterdir()):
                if not book_dir.is_dir():
                    continue
                pdfs = sorted(book_dir.glob("*.pdf"))
                if not pdfs:
                    continue

                chapters: list[DiscoveredChapter] = []
                inferred_code = book_dir.name[:16].lower().replace(" ", "_")

                for pdf in pdfs:
                    bcode, ch_num, is_ps = parse_chapter_filename(pdf)
                    if CHAPTER_RE.match(pdf.name):
                        inferred_code = bcode
                    with fitz.open(pdf) as doc:
                        page_count = doc.page_count
                    chapters.append(
                        DiscoveredChapter(
                            path=pdf,
                            code=pdf.stem.lower(),
                            book_code=bcode,
                            chapter_number=ch_num,
                            is_prelims=is_ps,
                            page_count=page_count,
                            sha256=compute_sha256(pdf),
                        )
                    )

                language = infer_language(subject, book_dir.name, inferred_code)
                if only_language and language != only_language:
                    continue

                zip_path = book_dir / "Complete_Book.zip"
                zip_sha = compute_sha256(zip_path) if zip_path.exists() else None

                books.append(
                    DiscoveredBook(
                        class_grade=class_grade,
                        subject=subject,
                        title=book_dir.name,
                        book_code=inferred_code,
                        language=language,
                        zip_path=zip_path if zip_path.exists() else None,
                        zip_sha256=zip_sha,
                        chapters=chapters,
                    )
                )
    return books


async def register_discovered_books(
    db: AsyncSession,
    books: list[DiscoveredBook],
    edition_year: str = "2025-26",
    upload_to_storage: bool = False,
) -> dict[str, int]:
    storage = ObjectStorage() if upload_to_storage else None
    created_books = 0
    created_editions = 0
    created_chapters = 0

    for b in books:
        stmt = select(Textbook).where(
            Textbook.board == "NCERT",
            Textbook.class_grade == b.class_grade,
            Textbook.subject == b.subject,
            Textbook.book_code == b.book_code,
            Textbook.language == b.language,
        )
        tb = (await db.execute(stmt)).scalar_one_or_none()
        if tb is None:
            tb = Textbook(
                board="NCERT",
                class_grade=b.class_grade,
                subject=b.subject,
                book_code=b.book_code,
                title=b.title,
                language=b.language,
            )
            db.add(tb)
            await db.flush()
            created_books += 1

        edition_sha = b.zip_sha256 or hashlib.sha256(
            "|".join(c.sha256 for c in b.chapters).encode()
        ).hexdigest()
        total_pages = sum(c.page_count for c in b.chapters)

        ed_stmt = select(TextbookEdition).where(
            TextbookEdition.textbook_id == tb.id,
            TextbookEdition.edition_year == edition_year,
            TextbookEdition.sha256 == edition_sha,
        )
        ed = (await db.execute(ed_stmt)).scalar_one_or_none()
        if ed is None:
            ed = TextbookEdition(
                textbook_id=tb.id,
                edition_year=edition_year,
                source_url="https://ncert.nic.in/textbook.php",
                sha256=edition_sha,
                page_count=total_pages,
                status="catalogued",
            )
            db.add(ed)
            await db.flush()
            db.add(
                LicensingRecord(
                    textbook_edition_id=ed.id,
                    license_status="internal_pilot",
                    allowed_outputs={"lesson_plan": True, "raw_pdf_download": False},
                )
            )
            created_editions += 1

        for ch in b.chapters:
            ch_stmt = select(Chapter).where(
                Chapter.edition_id == ed.id,
                Chapter.code == ch.code,
            )
            existing_ch = (await db.execute(ch_stmt)).scalar_one_or_none()
            if existing_ch is None:
                obj_key = f"raw/NCERT/class_{b.class_grade}/{b.book_code}/{edition_year}/{ch.path.name}"
                if storage is not None:
                    storage.upload_file(ch.path, obj_key, content_type="application/pdf")
                db.add(
                    Chapter(
                        edition_id=ed.id,
                        chapter_number=ch.chapter_number,
                        code=ch.code,
                        title="Prelims" if ch.is_prelims else f"Chapter {ch.chapter_number or ch.code}",
                        is_prelims=ch.is_prelims,
                        raw_pdf_key=obj_key if storage else str(ch.path),
                        sha256=ch.sha256,
                    )
                )
                created_chapters += 1

    await db.commit()
    return {
        "books_created": created_books,
        "editions_created": created_editions,
        "chapters_created": created_chapters,
    }


async def _main(args: argparse.Namespace) -> None:
    books = scan_local_ncert(Path(args.scan_local), only_language=args.language)
    print(f"Discovered {len(books)} textbooks (language={args.language}).")
    if args.dry_run:
        for b in books:
            print(
                f"  Class {b.class_grade} | {b.subject} | {b.title} ({b.book_code}) "
                f"-> {len(b.chapters)} PDFs, {sum(c.page_count for c in b.chapters)} pages"
            )
        return

    async with AsyncSessionLocal() as db:
        stats = await register_discovered_books(
            db, books, edition_year=args.edition, upload_to_storage=args.upload_minio
        )
        print("Catalogued:", stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="NCERT Phase 1 Ingestion Collector")
    parser.add_argument("--scan-local", default="NCERT", help="Local NCERT root folder")
    parser.add_argument("--language", default="en", help="Language filter (default: en)")
    parser.add_argument("--edition", default="2025-26", help="Edition label")
    parser.add_argument("--upload-minio", action="store_true", help="Upload raw PDFs to MinIO")
    parser.add_argument("--dry-run", action="store_true", help="Scan without writing to DB")
    asyncio.run(_main(parser.parse_args()))
