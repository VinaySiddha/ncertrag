# Usage Guide: NCERT Lesson Planning Platform

This guide covers daily operation, textbook ingestion, lesson generation, AI/OCR configuration, and maintenance.

---

## 1. Downloading NCERT Textbooks (`app.py`)

`app.py` downloads official NCERT textbooks for **Classes 1–12** into `NCERT/Class_<n>/<Subject>/<Book>/` with resumable downloads.

```bash
# Preview available books without downloading
.venv/bin/python app.py --dry-run --show

# Download all Classes 1-12
.venv/bin/python app.py --include-chapters
```
> Note: `playwright` is an optional extra (`uv pip install -e ".[scraper]"` followed by `playwright install chromium`) if running `app.py` inside `.venv`.

---

## 2. Cataloguing & Extracting Textbooks

### Catalogue Local PDFs into PostgreSQL
```bash
.venv/bin/python -m ncert_platform.ingestion.collector --scan-local NCERT --language en
```
- Computes `sha256` checksums, parses NCERT book codes (e.g. `eemm101.pdf` -> `eemm1`, Chapter 1), counts pages, and creates `LicensingRecord` entries (`internal_pilot` by default).
- Add `--dry-run` to inspect discovered books without modifying the database.

### Extract Pages, Text, and Diagrams
```bash
# Extract up to 2 chapters from Class 5 Math-Mela (eemm1)
.venv/bin/python -m ncert_platform.ingestion.run_extraction --class-grade 5 --book-code eemm1 --limit 2
```
- Renders ground-truth page PNGs and crops diagrams to `data/assets/` (or MinIO/S3 if configured).
- Routes each page through `fast` (PyMuPDF) or `high_assurance` (specialist adapters + QA flag).

### Background Worker Queue (Dramatiq)
For batch extraction and embedding indexing in the background:
```bash
.venv/bin/dramatiq ncert_platform.workers
```

---

## 3. Seeding Curriculum, Knowledge Graph & Pedagogy

```bash
# Seed NCF-SE 2023 nodes, concept progression edges, and index extracted elements
.venv/bin/python -m ncert_platform.knowledge.seed_pilot

# Seed TeachingMethod templates, active PedagogyProfile, and ResearchSource library
.venv/bin/python -m ncert_platform.pedagogy.seed_pedagogy
```

---

## 4. Generating & Exporting Lesson Plans

### Via the Web Workspace
1. Start the backend (`uvicorn ncert_platform.main:app --reload --app-dir backend`) and frontend (`cd frontend && npm run dev`).
2. Open `http://localhost:3000`.
3. Use the **Planner** tab to select a Textbook, Chapter, Topic, and Duration, then click **Generate Lesson Plan**.
4. Export directly as **HTML** (with KaTeX math rendering), **PDF**, or **DOCX**.
5. Use **Explorer** for Hybrid RAG search, **QA Review** for pages needing verification, and **Pedagogy** to inspect the active profile.

### Via API (`curl`)
```bash
# 1. Generate a 50-minute daily lesson plan
curl -X POST http://127.0.0.1:8000/api/v1/lessons/generate \
  -H "Content-Type: application/json" \
  -d '{"chapter_id":"<CHAPTER_UUID>","topic":"Large Numbers and Lakhs","duration_minutes":50}'

# 2. Generate a 5-day weekly progression
curl -X POST http://127.0.0.1:8000/api/v1/lessons/weekly \
  -H "Content-Type: application/json" \
  -d '{"chapter_id":"<CHAPTER_UUID>","weekly_topic":"Fractions","days":5,"duration_minutes":50}'

# 3. Export PDF or DOCX
curl -O http://127.0.0.1:8000/api/v1/lessons/<LESSON_ID>/pdf
curl -O http://127.0.0.1:8000/api/v1/lessons/<LESSON_ID>/docx
```

---

## 5. Configuring Hybrid AI & Specialist OCR

Edit `.env` to enable Cloud LLMs or Local Ollama:

```env
# Cloud LLM (gemini or openai)
CLOUD_LLM_PROVIDER=gemini
CLOUD_LLM_API_KEY=your_api_key_here
CLOUD_LLM_MODEL=gemini-2.5-flash

# Local Ollama (optional)
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_EMBED_MODEL=bge-m3
OLLAMA_SMALL_MODEL=qwen2.5:7b
```
- **Routing order**: Cloud LLM (if `CLOUD_LLM_API_KEY` is set) → Local Ollama (if running) → Deterministic Template Fallback (offline, $0 cost).
- **Specialist OCR**: Installing `docling`, `paddleocr`, or `nougat` in `.venv` automatically activates them in `ncert_platform/ingestion/specialists.py` for `high_assurance` pages.

---

## 6. Database Migrations & Testing

```bash
# Run full test suite (unit + golden QA benchmark + PDF/DOCX exporters)
.venv/bin/pytest -v

# Create and apply a new Alembic migration after editing models.py
.venv/bin/alembic revision --autogenerate -m "describe_change"
.venv/bin/alembic upgrade head
```
