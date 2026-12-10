#!/usr/bin/env python3
"""
NCERT textbook downloader for Classes 1-12.

Features:
  - Complete-book ZIPs use the direct site link, with a streaming fallback
  - Resumable downloads (HTTP Range) so dropped connections don't restart at 0
  - .part files are kept between retries
  - Truncation check using Content-Length
  - SSL warning silenced

Install:
    pip install playwright requests urllib3
    playwright install chromium

Run:
    python app.py --dry-run --show
    python app.py
    python app.py --include-chapters
    python app.py --timeout 180
    python app.py --output "/path/to/NCERT"

Files:
    NCERT/Class_1/<Subject>/<Book>/
"""

import argparse
import re
import time
import zipfile
import requests
import urllib3
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

from playwright.sync_api import sync_playwright

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

URL = "https://ncert.nic.in/textbook.php"
DEFAULT_OUT = Path("NCERT")
ALLOWED_CLASSES = set(range(1, 13))
DELAY = 2
RETRIES = 15
TIMEOUT = 90


def safe_name(value):
    value = unquote(str(value or "")).strip()
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value)
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"_+", "_", value)
    return value.strip(" ._-") or "Unknown"


def norm(value):
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def class_number(label):
    label = str(label or "").upper()
    roman_map = {
        "XII": 12,
        "XI": 11,
        "X": 10,
        "IX": 9,
        "VIII": 8,
        "VII": 7,
        "VI": 6,
        "IV": 4,
        "V": 5,
        "III": 3,
        "II": 2,
        "I": 1,
    }
    match = re.search(r"\b(XII|XI|X|IX|VIII|VII|VI|IV|V|III|II|I)\b", label)
    if match:
        return roman_map[match.group(1)]
    match = re.search(r"\b(1[0-2]|[1-9])\b", label)
    return int(match.group(1)) if match else None


def get_options(select):
    rows = select.evaluate(
        "el => Array.from(el.options).map(o => [o.value, (o.textContent || '').trim()])"
    )
    return [
        (value, label)
        for value, label in rows
        if value and not norm(label).lstrip(". ").startswith("select")
    ]


def wait_for_options(select, page, timeout=None):
    end = time.time() + (timeout or TIMEOUT)
    while time.time() < end:
        try:
            if get_options(select):
                return True
        except Exception:
            pass
        page.wait_for_timeout(500)
    return False


def dropdowns(page):
    selects = page.locator("select")
    selects.first.wait_for(timeout=TIMEOUT * 1000)
    if selects.count() < 3:
        raise RuntimeError(
            f"Expected 3 dropdowns (Class, Subject, Book); found {selects.count()}."
        )
    return selects.nth(0), selects.nth(1), selects.nth(2)


def open_page(page):
    page.goto(URL, wait_until="domcontentloaded", timeout=TIMEOUT * 1000)


def click_go(page):
    go = page.locator("input[value='Go'], button:text-is('Go')")
    if not go.count():
        raise RuntimeError("Could not find the Go button.")
    go.first.click()
    try:
        page.wait_for_load_state("domcontentloaded", timeout=8000)
    except Exception:
        pass


def collect_links(page, complete_only=False):
    """Collect chapter and complete-book links from the result list."""
    rows = page.eval_on_selector_all(
        "a[href]",
        """els => els.map(a => {
            const href = a.getAttribute('href') || '';
            const anchor = (a.innerText || a.textContent || '').trim();
            let context = '';
            let node = a;
            for (let i = 0; i < 5 && node; i++, node = node.parentElement) {
                const tag = (node.tagName || '').toLowerCase();
                const txt = (node.innerText || node.textContent || '').trim();
                if (txt && (tag === 'tr' || tag === 'li')) {
                    context = txt;
                    break;
                }
                if (txt.length > context.length && txt.length < 180) context = txt;
            }
            return {href, anchor, context};
        })"""
    )

    results, seen = [], set()
    for row in rows:
        href = (row.get("href") or "").strip()
        anchor = row.get("anchor") or ""
        context = row.get("context") or ""
        if not href or href.lower().startswith(("javascript:", "#", "mailto:")):
            continue

        full_url = urljoin(page.url, href)
        is_complete = "download complete book" in norm(anchor + " " + context)
        anchor_text = norm(anchor)

        if is_complete:
            kind = "complete"
        elif anchor_text in {"open", "(open)"}:
            kind = "chapter"
        else:
            continue

        if complete_only and kind != "complete":
            continue
        if full_url in seen:
            continue
        seen.add(full_url)
        results.append({
            "url": full_url,
            "result_page": page.url,
            "kind": kind,
            "anchor": anchor,
            "context": context,
        })

    return results


def wait_for_result_links(page, complete_only=False):
    end = time.time() + TIMEOUT
    while time.time() < end:
        try:
            links = collect_links(page, complete_only)
            if links:
                page.wait_for_timeout(1200)
                return collect_links(page, complete_only)
        except Exception:
            pass
        page.wait_for_timeout(1000)
    raise RuntimeError("No chapter/complete-book download links appeared after clicking Go.")


def select_book_and_load(page, class_value, subject_value, book_value,
                         complete_only=False):
    """Select Class -> Subject -> Book, click Go, and collect download links."""
    open_page(page)
    class_select, subject_select, book_select = dropdowns(page)

    class_select.select_option(value=class_value)
    if not wait_for_options(subject_select, page):
        raise RuntimeError("Subject dropdown did not load.")

    if subject_value not in {v for v, _ in get_options(subject_select)}:
        raise RuntimeError("Subject is no longer available.")
    subject_select.select_option(value=subject_value)

    if not wait_for_options(book_select, page):
        raise RuntimeError("Book dropdown did not load after selecting subject.")

    if book_value not in {v for v, _ in get_options(book_select)}:
        raise RuntimeError("Book is no longer available.")
    book_select.select_option(value=book_value)

    page.wait_for_timeout(400)
    click_go(page)
    return wait_for_result_links(page, complete_only)


def make_filename(record, index):
    path_name = unquote(Path(urlparse(record["url"]).path).name)
    extension = Path(path_name).suffix.lower()
    if extension not in {".pdf", ".zip"}:
        extension = ".pdf"

    if record["kind"] == "complete":
        return "Complete_Book" + extension

    label = record.get("context") or record.get("anchor") or ""
    label = re.sub(r"\(\s*open\s*\)", "", label, flags=re.I)
    label = re.sub(r"\b(open|download)\b", "", label, flags=re.I)
    label = re.sub(r"\s+", " ", label).strip(" -:\n\t")
    if len(label) > 70:
        label = record.get("anchor") or ""
    if not label or norm(label) == "open":
        label = Path(path_name).stem or f"Chapter_{index:02d}"

    return f"{index:02d}_{safe_name(label)}{extension}"


def valid_file_bytes(data, destination):
    """Reject HTML/error pages accidentally returned for a PDF/ZIP URL."""
    if not data:
        return False, "empty response"

    suffix = destination.suffix.lower()
    if suffix == ".pdf":
        if b"%PDF-" not in data[:1024]:
            preview = data[:120].decode("utf-8", errors="replace")
            return False, f"response is not a PDF (first bytes: {preview!r})"
        return True, ""

    if suffix == ".zip":
        if not data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
            preview = data[:120].decode("utf-8", errors="replace")
            return False, f"response is not a ZIP file (first bytes: {preview!r})"
        return True, ""

    beginning = data[:512].lstrip().lower()
    if beginning.startswith((b"<!doctype html", b"<html", b"<head", b"<body")):
        return False, "server returned an HTML page instead of a document"
    return True, ""


def resolve_target_url(page, url):
    """For internal NCERT 'Open' routes, find the real PDF/ZIP URL."""
    if page is None or "textbook.php?" not in url:
        return url

    page.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT * 1000)
    found = page.locator("body").evaluate(
        """() => {
            const nodes = [...document.querySelectorAll(
              'a[href], iframe[src], embed[src], object[data]'
            )];
            return nodes.map(n => n.href || n.src || n.data || '').filter(Boolean);
        }"""
    )
    candidates = [
        urljoin(page.url, item) for item in found
        if re.search(r"\.(pdf|zip)(?:$|[?#])", item, re.I)
    ]
    if candidates:
        return candidates[0]
    if re.search(r"\.(pdf|zip)(?:$|[?#])", page.url, re.I):
        return page.url
    raise RuntimeError(
        "NCERT Open link returned an HTML page with no PDF/ZIP link. "
        f"Page: {page.url}"
    )


def download(session, url, destination, dry_run, page=None, kind="chapter",
             result_page=None):
    """Click complete-book ZIP links with a streaming fallback; resume chapters."""
    if destination.exists() and destination.stat().st_size > 0:
        with destination.open("rb") as fh:
            existing = fh.read(1024)
        valid, reason = valid_file_bytes(existing, destination)
        if valid:
            print(f"      skip existing valid file: {destination.name}")
            return True
        print(f"      removing invalid existing file {destination.name}: {reason}")
        destination.unlink()

    print(f"      {'would download' if dry_run else 'download'}: {destination.name}")
    if dry_run:
        return True

    base_headers = {
        "Referer": URL,
        "Accept": "application/pdf,application/zip,application/octet-stream,*/*",
        "Accept-Encoding": "identity",  # so Content-Length matches real bytes
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120 Safari/537.36"
        ),
    }

    temp = destination.with_name(destination.name + ".part")
    target_url = None
    complete_zip = kind == "complete" and destination.suffix.lower() == ".zip"
    browser_download_cancelled = False

    for attempt in range(1, RETRIES + 1):
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            browser_saved = False

            if complete_zip and not browser_download_cancelled:
                if page is None or not result_page:
                    raise RuntimeError("Browser page is required to click the complete-book ZIP link.")
                if page.url != result_page:
                    page.goto(
                        result_page,
                        wait_until="domcontentloaded",
                        timeout=TIMEOUT * 1000,
                    )

                links = page.locator("a[href]")
                direct_link = None
                for index in range(links.count()):
                    link = links.nth(index)
                    href = link.get_attribute("href")
                    if href and urljoin(page.url, href) == url:
                        direct_link = link
                        break
                if direct_link is None:
                    raise RuntimeError(f"Complete-book ZIP link not found on {page.url}")

                temp.unlink(missing_ok=True)
                browser_download = None
                try:
                    with page.expect_download(timeout=TIMEOUT * 1000) as download_info:
                        direct_link.click()
                    browser_download = download_info.value
                    browser_download.save_as(str(temp))
                except Exception as exc:
                    if browser_download is None or browser_download.failure() != "canceled":
                        raise
                    browser_download_cancelled = True
                    target_url = url
                    temp.unlink(missing_ok=True)
                    print(
                        "      browser canceled the ZIP download; "
                        f"streaming the same direct link instead ({exc})"
                    )
                else:
                    browser_saved = True
                    expected_total = None

            if not browser_saved:
                if target_url is None:
                    target_url = resolve_target_url(page, url)

                resume_from = temp.stat().st_size if temp.exists() else 0
                headers = dict(base_headers)
                if resume_from:
                    headers["Range"] = f"bytes={resume_from}-"

                with session.get(
                    target_url,
                    headers=headers,
                    stream=True,
                    timeout=(30, 60),
                    allow_redirects=True,
                    verify=False,
                ) as response:
                    status = response.status_code
                    content_type = response.headers.get("content-type", "").lower()

                    if status == 416:
                        # Range not satisfiable: .part is probably already complete.
                        expected_total = None
                    elif not response.ok:
                        raise RuntimeError(f"HTTP {status} for {response.url}")
                    else:
                        if "text/html" in content_type:
                            raise RuntimeError(
                                f"NCERT returned HTML instead of a document: {response.url}"
                            )

                        length = int(response.headers.get("content-length") or 0)
                        if status == 206:
                            mode = "ab"
                            expected_total = resume_from + length if length else None
                        else:
                            # Server ignored Range (200): start over
                            mode = "wb"
                            resume_from = 0
                            expected_total = length or None

                        if resume_from:
                            print(f"      resuming from {resume_from:,} bytes")

                        with temp.open(mode) as output:
                            for chunk in response.iter_content(chunk_size=256 * 1024):
                                if chunk:
                                    output.write(chunk)

            if not temp.exists() or temp.stat().st_size == 0:
                raise RuntimeError("Downloaded file is empty.")

            size = temp.stat().st_size
            if expected_total and size < expected_total:
                raise RuntimeError(
                    f"Incomplete download ({size:,} of {expected_total:,} bytes)"
                )

            with temp.open("rb") as fh:
                first = fh.read(1024)
            valid, reason = valid_file_bytes(first, destination)
            if not valid:
                temp.unlink(missing_ok=True)
                raise RuntimeError(f"Not a valid {destination.suffix}: {reason}")

            temp.replace(destination)
            print(f"      saved and verified: {destination.name} ({size:,} bytes)")
            time.sleep(DELAY)
            return True

        except Exception as exc:
            # Keep the .part file so the next attempt resumes it.
            have = temp.stat().st_size if temp.exists() else 0
            print(
                f"      {type(exc).__name__}: {exc} "
                f"(attempt {attempt}/{RETRIES}, have {have:,} bytes)"
            )
            time.sleep(min(3 * attempt, 20))

    return False


def extract_pdfs_from_zip(archive_path, output_folder):
    """Safely extract valid PDF files from a downloaded NCERT ZIP archive."""
    try:
        with zipfile.ZipFile(archive_path) as archive:
            bad_member = archive.testzip()
            if bad_member:
                raise RuntimeError(f"ZIP integrity check failed at {bad_member}")

            extracted = 0
            for info in archive.infolist():
                if info.is_dir() or Path(info.filename).suffix.lower() != ".pdf":
                    continue

                filename = safe_name(Path(info.filename).name)
                if not filename.lower().endswith(".pdf"):
                    filename += ".pdf"
                data = archive.read(info)
                if b"%PDF-" not in data[:1024]:
                    print(f"      skip non-PDF ZIP member: {info.filename}")
                    continue

                target = output_folder / filename
                if target.exists() and target.stat().st_size > 0:
                    with target.open("rb") as fh:
                        if b"%PDF-" in fh.read(1024):
                            print(f"      extracted PDF already exists: {filename}")
                            extracted += 1
                            continue
                temp = target.with_name(target.name + ".part")
                temp.write_bytes(data)
                temp.replace(target)
                print(f"      extracted PDF: {filename} ({len(data):,} bytes)")
                extracted += 1

            return extracted
    except zipfile.BadZipFile as exc:
        raise RuntimeError(f"Downloaded file is not a readable ZIP archive: {exc}")


def main():
    global TIMEOUT

    parser = argparse.ArgumentParser(
        description="Download NCERT complete books for Classes 1-6."
    )
    parser.add_argument("--dry-run", action="store_true",
                        help="List detected books/files without downloading.")
    parser.add_argument("--show", action="store_true",
                        help="Show the browser while running.")
    download_mode = parser.add_mutually_exclusive_group()
    download_mode.add_argument(
        "--complete-only", dest="complete_only", action="store_true",
        help="Download only complete-book files (default)."
    )
    download_mode.add_argument(
        "--include-chapters", dest="complete_only", action="store_false",
        help="Also download individual chapter files."
    )
    parser.set_defaults(complete_only=True)
    parser.add_argument("--timeout", type=int, default=TIMEOUT,
                        help="Wait time in seconds (default: %(default)s).")
    parser.add_argument("--output", default=str(DEFAULT_OUT),
                        help="Output directory (default: ./NCERT).")
    args = parser.parse_args()

    TIMEOUT = max(15, args.timeout)
    output_root = Path(args.output)
    failures = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.show)
        context = browser.new_context(ignore_https_errors=True, accept_downloads=True)
        context.set_default_timeout(TIMEOUT * 1000)
        page = context.new_page()

        http_session = requests.Session()
        for cookie in context.cookies(["https://ncert.nic.in"]):
            http_session.cookies.set(
                cookie["name"], cookie["value"],
                domain=cookie.get("domain"), path=cookie.get("path", "/")
            )

        print("Loading NCERT: Class -> Subject -> Book")
        open_page(page)
        class_select, subject_select, book_select = dropdowns(page)

        classes = [
            (value, label, class_number(label))
            for value, label in get_options(class_select)
            if class_number(label) in ALLOWED_CLASSES
        ]
        print(f"Found {len(classes)} classes in the requested range.")

        for class_value, class_label, number in classes:
            print(f"\n========== Class {number} ==========")
            try:
                open_page(page)
                class_select, subject_select, book_select = dropdowns(page)
                class_select.select_option(value=class_value)

                if not wait_for_options(subject_select, page):
                    raise RuntimeError("Subject options did not load.")

                subjects = get_options(subject_select)
                print(f"Subjects found: {len(subjects)}")

                for subject_value, subject_label in subjects:
                    print(f"\nClass {number} | Subject: {subject_label}")
                    try:
                        open_page(page)
                        class_select, subject_select, book_select = dropdowns(page)
                        class_select.select_option(value=class_value)

                        if not wait_for_options(subject_select, page):
                            raise RuntimeError("Subject options did not load.")
                        subject_select.select_option(value=subject_value)

                        if not wait_for_options(book_select, page):
                            raise RuntimeError("Book options did not load.")

                        books = get_options(book_select)
                        if not books:
                            print("  No books listed for this subject.")
                            continue

                        print(f"  Books found: {len(books)}")
                        for book_value, book_label in books[:1]:
                            print(f"\n  Book: {book_label}")
                            try:
                                links = select_book_and_load(
                                    page, class_value, subject_value, book_value,
                                    args.complete_only
                                )

                                folder = (
                                    output_root
                                    / f"Class_{number}"
                                    / safe_name(subject_label)
                                    / safe_name(book_label)
                                )

                                ok = True
                                chapter_index = 0
                                for record in links:
                                    if record["kind"] == "chapter":
                                        chapter_index += 1
                                        index = chapter_index
                                    else:
                                        index = 0

                                    filename = make_filename(record, index)
                                    destination = folder / filename
                                    downloaded = download(
                                        http_session,
                                        record["url"],
                                        destination,
                                        args.dry_run,
                                        page=page,
                                        kind=record["kind"],
                                        result_page=record["result_page"],
                                    )
                                    if not downloaded:
                                        ok = False
                                    elif destination.suffix.lower() == ".zip" and not args.dry_run:
                                        try:
                                            count = extract_pdfs_from_zip(destination, folder)
                                            if count == 0:
                                                print(
                                                    "      ZIP is valid, but contains no PDF files; "
                                                    "the original ZIP has been kept."
                                                )
                                        except Exception as exc:
                                            print(f"      ZIP extraction error: {exc}")
                                            ok = False

                                if ok and not args.dry_run:
                                    folder.mkdir(parents=True, exist_ok=True)
                                    marker = ".done_complete" if args.complete_only else ".done"
                                    (folder / marker).touch()
                                elif not ok:
                                    failures.append(
                                        f"Class {number} / {subject_label} / {book_label}"
                                    )

                            except Exception as exc:
                                print(f"  ERROR: {exc}")
                                failures.append(
                                    f"Class {number} / {subject_label} / {book_label}"
                                )
                                time.sleep(2)

                    except Exception as exc:
                        print(f"  ERROR processing subject {subject_label}: {exc}")
                        failures.append(f"Class {number} / {subject_label}")
                        time.sleep(2)

            except Exception as exc:
                print(f"  ERROR: {exc}")
                failures.append(f"Class {number}")
                time.sleep(2)

        browser.close()

    print("\nFinished.")
    print(f"Output folder: {output_root.resolve()}")
    if failures:
        print("\nItems that need retrying (just re-run the script; it resumes):")
        for item in failures:
            print(" - " + item)


if __name__ == "__main__":
    main()