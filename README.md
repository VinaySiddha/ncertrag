# NCERT Educational Knowledge & Lesson Planning Platform

An end-to-end, OSS-first educational knowledge infrastructure and pedagogy-aware lesson planning platform built around NCERT textbooks (Classes 1–12) and NCF-SE 2023.

## Architecture Overview

- **Layer 1 — Document Intelligence** (`backend/ncert_platform/ingestion/`):
  - `collector.py`: Scans downloaded NCERT PDFs, computes SHA-256 checksums, counts pages, and catalogues textbooks/editions/chapters in PostgreSQL.
  - `inspector.py` & `extractor.py`: Routes pages between a **Fast Path** (PyMuPDF) and **High-Assurance Path** (Docling / PaddleOCR / Nougat adapters), renders ground-truth page PNGs, crops diagrams, scores extraction QA, and flags uncertain pages (`needs_review`).
- **Layer 2 — Educational Knowledge Graph & Hybrid RAG** (`backend/ncert_platform/knowledge/`):
  - `graph.py`: PostgreSQL adjacency tables + `WITH RECURSIVE` CTEs for prerequisite traversal, misconceptions, and NCF-SE 2023 learning outcomes.
  - `hybrid_rag.py`: Metadata-filtered Full-Text Search (`TSVECTOR`) + `pgvector` cosine similarity combined via Reciprocal Rank Fusion (RRF).
- **Layer 3 — Pedagogy & Research Engine** (`backend/ncert_platform/pedagogy/`):
  - Versioned `PedagogyProfile`, modular `TeachingMethod` templates (CRA, 5E Inquiry), and curated `ResearchSource` evidence.
- **Layer 4 — 5-Stage Lesson Engine & Renderers** (`backend/ncert_platform/planning/`):
  - `LLMRouter` (Cloud Gemini/OpenAI, Local Ollama, or offline deterministic fallback) + strict Pydantic v2 schemas + deterministic validators (timing sum, element/page provenance, balanced LaTeX) + HTML/KaTeX, PDF, and DOCX exporters.
- **Frontend Workspace** (`frontend/`):
  - Next.js 15 + Tailwind CSS 4 workspace with Lesson Planner, Hybrid RAG Explorer, QA Review queue, and Pedagogy viewer.

## Repository Layout

```text
ncert_downloader/
├── app.py                      # Standalone NCERT textbook downloader (Classes 1–12)
├── docker-compose.yml          # PostgreSQL 16 + pgvector, Redis, MinIO, Ollama
├── pyproject.toml              # Python package & dependencies
├── alembic.ini                 # Alembic migration config
├── backend/
│   ├── alembic/                # Database migrations
│   ├── ncert_platform/         # FastAPI app, DB models, ingestion, knowledge, pedagogy, planning, workers
│   └── tests/                  # Unit, integration, and golden QA benchmark tests
├── frontend/                   # Next.js Teacher Workspace
├── README.md
└── USAGE_GUIDE.md
```

## Quick Start

### 1. Start Infrastructure
```bash
cp .env.example .env
docker compose up -d postgres redis
```

### 2. Install Backend & Initialize Database
```bash
uv venv --python 3.12
UV_CONCURRENT_DOWNLOADS=2 uv pip install -e ".[dev]"
.venv/bin/python -m ncert_platform.db.init_db
.venv/bin/alembic stamp head
```

### 3. Catalogue, Extract & Seed Pilot Data
```bash
.venv/bin/python -m ncert_platform.ingestion.collector --scan-local NCERT
.venv/bin/python -m ncert_platform.ingestion.run_extraction --class-grade 5 --book-code eemm1 --limit 1
.venv/bin/python -m ncert_platform.knowledge.seed_pilot
.venv/bin/python -m ncert_platform.pedagogy.seed_pedagogy
```

### 4. Run Backend & Frontend
```bash
# Terminal 1: FastAPI Backend (http://127.0.0.1:8000/docs)
.venv/bin/uvicorn ncert_platform.main:app --reload --app-dir backend

# Terminal 2: Next.js Workspace (http://localhost:3000)
cd frontend && npm install && npm run dev
```

### 5. Run Tests
```bash
.venv/bin/pytest -v
```

See [USAGE_GUIDE.md](./USAGE_GUIDE.md) for detailed workflows, API examples, background workers, and LLM configuration.
