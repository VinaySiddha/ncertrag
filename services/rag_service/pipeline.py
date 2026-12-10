"""Stage 4: Lexical + Dense Reciprocal Rank Fusion (RRF) re-ranker."""

from __future__ import annotations

import re
from typing import Any

TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def lexical_overlap_score(query: str, document: str) -> float:
    q_tokens = set(TOKEN_RE.findall(query.lower()))
    if not q_tokens:
        return 0.0
    d_tokens = set(TOKEN_RE.findall(document.lower()))
    if not d_tokens:
        return 0.0
    return len(q_tokens & d_tokens) / len(q_tokens)


def rerank_with_rrf(
    query: str,
    candidates: list[dict[str, Any]],
    limit: int = 8,
    max_per_page: int = 2,
) -> list[dict[str, Any]]:
    """Fuse dense vector rank and lexical overlap rank via RRF, with per-page diversity cap."""
    if not candidates:
        return []

    # Candidates arrive ordered by dense similarity (rank 1..N)
    for idx, c in enumerate(candidates, start=1):
        c["_dense_rank"] = idx
        c["lexical_score"] = round(lexical_overlap_score(query, c.get("content_text", "")), 4)

    # Sort copy by lexical_score desc to assign lexical rank
    lex_sorted = sorted(candidates, key=lambda x: x["lexical_score"], reverse=True)
    for idx, c in enumerate(lex_sorted, start=1):
        c["_lex_rank"] = idx

    for c in candidates:
        dense_rrf = 1.0 / (60 + c["_dense_rank"])
        lex_rrf = (1.0 / (60 + c["_lex_rank"])) if c["lexical_score"] > 0 else 0.0
        c["rrf_score"] = round(dense_rrf + lex_rrf, 6)
        c["score"] = c["rrf_score"]
        c.pop("_dense_rank", None)
        c.pop("_lex_rank", None)

    ranked = sorted(candidates, key=lambda x: x["rrf_score"], reverse=True)

    # Enforce per-page diversity so one page doesn't dominate all slots
    selected: list[dict[str, Any]] = []
    page_counts: dict[tuple[str, int], int] = {}
    for item in ranked:
        key = (str(item.get("chapter_id", "")), int(item.get("page_number", 0)))
        if page_counts.get(key, 0) >= max_per_page:
            continue
        page_counts[key] = page_counts.get(key, 0) + 1
        selected.append(item)
        if len(selected) >= limit:
            break

    return selected
