from pathlib import Path
import httpx
import pytest

from services.gateway_service.main import _resolve_upstream
from services.gateway_service.main import app as gateway_app
from services.ingestion_service.main import app as ingestion_app
from services.knowledge_service.main import app as knowledge_app
from services.pedagogy_service.main import app as pedagogy_app
from services.planning_service.main import app as planning_app
from services.rag_service.chroma_store import ChromaRAGStore
from services.rag_service.chunker import build_chunks_from_elements, clean_text
from services.rag_service.main import app as rag_app
from services.rag_service.pipeline import rerank_with_rrf


@pytest.mark.asyncio
async def test_chroma_rag_store_index_and_filter(tmp_path: Path):
    store = ChromaRAGStore(persist_dir=tmp_path / "chroma", collection_name="test_ncert")
    res = await store.index_items(
        [
            {
                "element_id": "el-5-1",
                "content_text": "Ten thousand is written as 10,000 and one lakh is 1,00,000.",
                "class_grade": 5,
                "subject": "Mathematics",
                "language": "en",
                "chapter_id": "ch-5",
                "chapter_code": "eemm101",
                "chapter_title": "Chapter 1",
                "page_number": 2,
                "element_type": "paragraph",
            },
            {
                "element_id": "el-8-1",
                "content_text": "Force is a push or pull acting on an object.",
                "class_grade": 8,
                "subject": "Science",
                "language": "en",
                "chapter_id": "ch-8",
                "chapter_code": "hesc108",
                "chapter_title": "Force",
                "page_number": 10,
                "element_type": "paragraph",
            },
        ]
    )
    assert res["indexed"] == 2

    hits = await store.search(query="lakh thousand", class_grade=5, subject="Mathematics", limit=5)
    assert len(hits) == 1
    assert hits[0]["element_id"] == "el-5-1"
    assert hits[0]["page_number"] == 2


def test_gateway_upstream_routing():
    assert _resolve_upstream("/textbooks")[0].endswith(":8001")
    assert _resolve_upstream("/search/hybrid")[1] == "/search"
    assert _resolve_upstream("/concepts/fractions/prerequisites")[0].endswith(":8003")
    assert _resolve_upstream("/pedagogy/active")[0].endswith(":8004")
    assert _resolve_upstream("/lessons/generate")[0].endswith(":8005")


@pytest.mark.asyncio
async def test_all_microservice_health_endpoints():
    for app_obj, name in [
        (gateway_app, "gateway_service"),
        (ingestion_app, "ingestion_service"),
        (knowledge_app, "knowledge_service"),
        (pedagogy_app, "pedagogy_service"),
        (planning_app, "planning_service"),
        (rag_app, "rag_service"),
    ]:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_obj), base_url="http://test") as c:
            resp = await c.get("/health")
            assert resp.status_code == 200
            assert resp.json()["service"] == name


def test_rag_chunker_cleans_boilerplate_and_merges():
    assert clean_text("Reprint 2026-27\n12\nTen thousand is 10,000.") == "Ten thousand is 10,000."
    chunks = build_chunks_from_elements(
        [
            {
                "element_id": "e1",
                "content_text": "Ten thousand is 10,000.",
                "class_grade": 5,
                "subject": "Mathematics",
                "chapter_id": "ch1",
                "page_number": 1,
            },
            {
                "element_id": "e2",
                "content_text": "One lakh is written as 1,00,000 in the Indian system.",
                "class_grade": 5,
                "subject": "Mathematics",
                "chapter_id": "ch1",
                "page_number": 1,
            },
        ],
        max_chars=500,
    )
    assert len(chunks) == 1
    assert "Ten thousand" in chunks[0].text and "One lakh" in chunks[0].text
    assert chunks[0].primary_element_id == "e1"


def test_rag_rrf_reranker_diversity():
    cands = [
        {"chunk_id": "c1", "chapter_id": "ch1", "page_number": 1, "content_text": "lakh number"},
        {"chunk_id": "c2", "chapter_id": "ch1", "page_number": 1, "content_text": "lakh"},
        {"chunk_id": "c3", "chapter_id": "ch1", "page_number": 1, "content_text": "another"},
        {"chunk_id": "c4", "chapter_id": "ch1", "page_number": 2, "content_text": "thousand lakh"},
    ]
    out = rerank_with_rrf("lakh thousand", cands, limit=4, max_per_page=2)
    assert len(out) == 3
    page1_count = sum(1 for x in out if x["page_number"] == 1)
    assert page1_count == 2
