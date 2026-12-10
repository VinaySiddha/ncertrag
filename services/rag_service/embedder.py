"""Stage 2: Standalone Embedding Client (Ollama bge-m3 + deterministic fallback)."""

from __future__ import annotations

import hashlib
import math
import re

import httpx

from ncert_platform.core.config import get_settings

EMBED_DIM = 1024
TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def hash_embed(text_input: str, dim: int = EMBED_DIM) -> list[float]:
    """Deterministic normalized token-hash fallback vector when Ollama is offline."""
    vec = [0.0] * dim
    tokens = TOKEN_RE.findall(text_input.lower())
    if not tokens:
        return vec
    for tok in tokens:
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


class EmbeddingClient:
    def __init__(self) -> None:
        settings = get_settings()
        self.base_url = settings.ollama_base_url.rstrip("/")
        self.model = settings.ollama_embed_model

    async def embed(self, text_input: str) -> tuple[list[float], str]:
        cleaned = (text_input or "").strip()
        if not cleaned:
            return [0.0] * EMBED_DIM, "empty"
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.post(
                    f"{self.base_url}/api/embeddings",
                    json={"model": self.model, "prompt": cleaned[:4000]},
                )
                if resp.status_code == 200:
                    emb = resp.json().get("embedding")
                    if isinstance(emb, list) and len(emb) == EMBED_DIM:
                        return emb, f"ollama:{self.model}"
        except Exception:
            pass
        return hash_embed(cleaned, EMBED_DIM), "fallback:hash_1024"
