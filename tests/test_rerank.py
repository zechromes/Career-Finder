"""Cross-encoder rerank: RRF fusion with the hybrid order, and retrieval fallback; no model."""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from langchain_core.documents import Document
from backend.search.matching import rerank


class FuseTests(unittest.TestCase):
    def test_model_order_lifts_a_job_without_replacing_the_hybrid_order(self):
        # Model prefers c, then a, then b, then d. Equal-weight RRF lifts c over b only.
        with patch.object(rerank, "LIMIT", 4):
            fused = rerank.fuse(list("abcde"), [2.0, 1.0, 3.0, 0.0], weight=1.0)
        self.assertEqual(fused, list("acbde"))  # e is past LIMIT and keeps its place

    def test_switch_defaults_on_and_turns_off(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertTrue(rerank.enabled())
        with patch.dict(os.environ, {"RERANKER": "off"}):
            self.assertFalse(rerank.enabled())


class RetrievalRerankTests(unittest.TestCase):
    def retrieve(self, scores):
        from backend.search.matching import retrieval

        docs = [Document(page_content=f"job {i}", metadata={"url": f"u{i}"}) for i in range(3)]
        store = MagicMock()
        store._collection.count.return_value = 3
        store.similarity_search.return_value = docs
        modules = {
            "langchain_chroma": SimpleNamespace(Chroma=MagicMock(return_value=store)),
            "langchain_openai": SimpleNamespace(OpenAIEmbeddings=MagicMock()),
        }
        with patch.dict("sys.modules", modules), patch.dict(
            os.environ, {"RERANKER": "on"}
        ), patch(
            "backend.search.matching.retrieval.corpus",
            return_value=(["u0", "u1", "u2"], docs, MagicMock()),
        ), patch(
            "backend.search.matching.retrieval.reciprocal_rank_fusion", return_value=[0, 1, 2]
        ), patch.object(rerank, "scores", scores):
            found = retrieval.retrieve_relevant_jobs("profile", "/unused", top_k=0, queries=["Python"])
        return [doc.page_content for doc in found]

    def test_rerank_reorders_before_the_shortlist(self):
        self.assertEqual(
            self.retrieve(lambda query, texts: [0.0, 0.0, 9.0][: len(texts)]),
            ["job 0", "job 2", "job 1"],
        )

    def test_model_failure_keeps_the_hybrid_order(self):
        def unavailable(query, texts):
            raise OSError("model download failed")

        self.assertEqual(self.retrieve(unavailable), ["job 0", "job 1", "job 2"])


if __name__ == "__main__":
    unittest.main()
