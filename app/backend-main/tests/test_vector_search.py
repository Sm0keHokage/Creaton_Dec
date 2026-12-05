"""Векторный поиск: построение индекса и косинусная выдача без сети."""

import pytest

from portal.search.builders import make_doc
from portal.search.vector import VectorIndex


class FakeEmbeddings:
    async def embed(self, texts, input_type="document", model=None):
        vectors = []
        for text in texts:
            vectors.append([1.0, 0.0] if "принтер" in text.lower() else [0.0, 1.0])
        return vectors, model or "fake"


@pytest.mark.asyncio
async def test_vector_index_ranks_by_cosine():
    docs = [
        make_doc(1, "Проблема с принтером", 1, ["не печатает"], ["печать"], ["принтер не печатает"]),
        make_doc(2, "Справка 2-НДФЛ", 2, ["справка о доходах"], ["ндфл"], ["нужна справка"]),
    ]
    index = await VectorIndex.build(docs, FakeEmbeddings(), "fake")
    hits = index.search([1.0, 0.0], 3)
    assert hits[0].service_id == 1
    assert hits[0].relevance == pytest.approx(1.0)
    assert hits[0].matched_term == "vector"
