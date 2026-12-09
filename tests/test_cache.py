"""Settings-page cache list and clear; temporary directories only."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend import cache, operator_access, runs
from backend.app import app


class CacheSettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        root = Path(self.tmp.name)
        caches = {
            name: (label, None, root / name)
            for name, (label, _, _) in cache.CACHES.items()
        }
        patch.object(cache, "CACHES", caches).start()
        (root / "job_descriptions" / "a").mkdir(parents=True)
        (root / "job_descriptions" / "a" / "one.json").write_text("12345")
        (root / "hyde_queries").mkdir()
        (root / "hyde_queries" / "two.json").write_text("123")
        self.root = root
        # Cache settings are operator-only; these requests carry the operator token.
        patch.dict("os.environ", {"ADMIN_TOKEN": "synthetic-operator-token"}).start()
        self.client = TestClient(
            app, headers={operator_access.HEADER: "synthetic-operator-token"}
        )

    def tearDown(self):
        patch.stopall()
        self.tmp.cleanup()

    def sizes(self, response):
        return {item["name"]: (item["files"], item["bytes"]) for item in response.json()}

    def test_lists_file_counts_and_sizes(self):
        sizes = self.sizes(self.client.get("/api/settings/cache"))
        self.assertEqual(sizes["job_descriptions"], (1, 5))
        self.assertEqual(sizes["job_index"], (0, 0))

    def test_clears_one_cache_or_all(self):
        sizes = self.sizes(self.client.delete("/api/settings/cache/job_descriptions"))
        self.assertEqual((sizes["job_descriptions"], sizes["hyde_queries"]), ((0, 0), (1, 3)))
        sizes = self.sizes(self.client.delete("/api/settings/cache"))
        self.assertEqual(set(sizes.values()), {(0, 0)})

    def test_clearing_the_index_drops_in_memory_corpora(self):
        from backend.search.matching import shared_index

        (self.root / "job_index").mkdir()
        shared_index._CORPORA["synthetic"] = ([], None)
        self.client.delete("/api/settings/cache/job_index")
        self.assertFalse((self.root / "job_index").exists())
        self.assertNotIn("synthetic", shared_index._CORPORA)

    def test_refuses_while_a_worker_runs_and_rejects_unknown_names(self):
        with patch.object(runs, "ACTIVE_WORKERS", {"run-1"}):
            response = self.client.delete("/api/settings/cache")
        self.assertEqual(response.status_code, 409)
        self.assertTrue((self.root / "hyde_queries" / "two.json").exists())
        self.assertEqual(self.client.delete("/api/settings/cache/other").status_code, 422)


if __name__ == "__main__":
    unittest.main()
