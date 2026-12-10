import math
from ncert_platform.knowledge.hybrid_rag import EMBED_DIM, _hash_embed


def test_hash_embed_normalized():
    vec = _hash_embed("Fractions represent equal parts of a whole")
    assert len(vec) == EMBED_DIM
    norm = math.sqrt(sum(v * v for v in vec))
    assert abs(norm - 1.0) < 1e-4


def test_hash_embed_empty():
    vec = _hash_embed("")
    assert len(vec) == EMBED_DIM
    assert all(v == 0.0 for v in vec)
