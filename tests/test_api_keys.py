"""Browser-held API keys: verification, per-request use, no server storage; no network calls."""

import io
import os
import threading
import unittest
from contextvars import copy_context
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend import api_keys, models
from backend.app import app
from backend.evaluation import providers
from backend.evaluation.runtime import EvaluationFailure

FAKE = "sk-synthetic-test-key-1234"
OTHER = "sk-synthetic-other-key-9999"


def rejected(*_args, **_kwargs):
    raise HTTPError("https://example.test", 401, "Unauthorized", {}, io.BytesIO())


def echo_app():
    """A tiny app that reports which key the middleware made available."""
    probe = FastAPI()
    probe.middleware("http")(api_keys.middleware)

    @probe.get("/key")
    def key():
        return {"key": api_keys.get("OPENAI_API_KEY")}

    return TestClient(probe)


class ApiKeyTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"OPENAI_API_KEY": "sk-from-dotenv-0000"})
        env.start()
        self.addCleanup(env.stop)
        for variable in api_keys.VARIABLES[1:]:
            os.environ.pop(variable, None)
        self.client = TestClient(app)

    def test_valid_key_is_verified_but_never_stored(self):
        with patch.object(api_keys, "urlopen", MagicMock()):
            response = self.client.post(
                "/api/settings/keys/openai/verify", json={"api_key": FAKE}
            )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(os.environ["OPENAI_API_KEY"], "sk-from-dotenv-0000")
        self.assertNotIn(FAKE, self.client.get("/api/settings/keys").text)

    def test_rejected_key_fails_verification(self):
        with patch.object(api_keys, "urlopen", rejected):
            response = self.client.post(
                "/api/settings/keys/anthropic/verify", json={"api_key": FAKE}
            )
        self.assertEqual(response.status_code, 422)

    def test_adzuna_needs_app_id(self):
        missing = self.client.post("/api/settings/keys/adzuna/verify", json={"api_key": FAKE})
        self.assertEqual(missing.status_code, 422)
        check = MagicMock()
        with patch.object(api_keys, "urlopen", check):
            response = self.client.post(
                "/api/settings/keys/adzuna/verify",
                json={"api_key": FAKE, "app_id": "synthetic-app"},
            )
        self.assertEqual(response.status_code, 204)
        self.assertIn("app_id=synthetic-app", check.call_args.args[0].full_url)

    def test_status_reports_only_env_keys_masked(self):
        statuses = {item["provider"]: item for item in self.client.get("/api/settings/keys").json()}
        self.assertEqual((statuses["openai"]["source"], statuses["openai"]["hint"]), ("env", "…0000"))
        self.assertIsNone(statuses["anthropic"]["source"])
        self.assertTrue(statuses["adzuna"]["needs_app_id"])

    def test_old_save_and_remove_routes_are_gone(self):
        self.assertEqual(
            self.client.put("/api/settings/keys/openai", json={"api_key": FAKE}).status_code, 404
        )
        self.assertEqual(self.client.delete("/api/settings/keys/openai").status_code, 404)

    def test_unknown_provider_is_rejected(self):
        response = self.client.post("/api/settings/keys/other/verify", json={"api_key": FAKE})
        self.assertEqual(response.status_code, 422)

    def test_request_header_overrides_env_for_that_request_only(self):
        probe = echo_app()
        header = {api_keys.header("OPENAI_API_KEY"): FAKE}
        self.assertEqual(api_keys.header("OPENAI_API_KEY"), "x-key-openai-api-key")
        self.assertEqual(probe.get("/key", headers=header).json()["key"], FAKE)
        # The next request without a header falls back to .env, not the previous browser.
        self.assertEqual(probe.get("/key").json()["key"], "sk-from-dotenv-0000")
        oversized = {api_keys.header("OPENAI_API_KEY"): "x" * 501}
        self.assertEqual(probe.get("/key", headers=oversized).json()["key"], "sk-from-dotenv-0000")

    def test_clients_and_worker_threads_use_the_request_key(self):
        reset = api_keys._KEYS.set({"OPENAI_API_KEY": FAKE})
        self.addCleanup(api_keys._KEYS.reset, reset)
        with patch("langchain_openai.ChatOpenAI") as chat:
            models.evaluation_llm("gpt")
        self.assertEqual(chat.call_args.kwargs["api_key"], FAKE)
        # Workers start in a copy of the request context, as the search service does.
        seen = []
        worker = threading.Thread(
            target=copy_context().run, args=(lambda: seen.append(api_keys.get("OPENAI_API_KEY")),)
        )
        worker.start()
        worker.join()
        self.assertEqual(seen, [FAKE])

    def test_availability_is_cached_per_key(self):
        providers._AVAILABILITY.clear()
        self.addCleanup(providers._AVAILABILITY.clear)
        env = patch.dict(os.environ, {"CAREER_EVALUATION_PREFLIGHT": "true"})
        env.start()
        self.addCleanup(env.stop)
        failure = EvaluationFailure("credentials", "Rejected.")
        reset = api_keys._KEYS.set({"OPENAI_API_KEY": FAKE})
        providers.mark_unavailable("gpt", failure)
        api_keys._KEYS.reset(reset)
        # Another browser's key is checked afresh instead of inheriting the failure.
        reset = api_keys._KEYS.set({"OPENAI_API_KEY": OTHER})
        self.addCleanup(api_keys._KEYS.reset, reset)
        with patch.object(providers, "create_evaluation_llm") as llm:
            self.assertIsNone(providers.check_availability("gpt"))
        llm.assert_called_once()
        self.assertNotIn(FAKE, repr(providers._AVAILABILITY))

    def test_page_policy_allows_only_its_own_inline_script(self):
        import base64
        import hashlib
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from backend import pages

        script = "document.documentElement.classList.add('dark')"
        with TemporaryDirectory() as directory:
            (Path(directory) / "index.html").write_text(
                f"<html><head><script>{script}</script></head></html>"
            )
            with patch.object(pages, "DIST_DIR", Path(directory)):
                policy = self.client.get("/").headers["content-security-policy"]
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        self.assertIn(f"script-src 'self' 'sha256-{digest}'", policy)
        self.assertIn("connect-src 'self'", policy)
        self.assertNotIn("unsafe-eval", policy)

    def test_settings_pages_survive_a_refresh(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from backend import pages

        with TemporaryDirectory() as directory:
            (Path(directory) / "index.html").write_text("<html>app</html>")
            with patch.object(pages, "DIST_DIR", Path(directory)):
                for path in ("/settings", "/settings/keys", "/settings/cache"):
                    response = self.client.get(path)
                    self.assertEqual(response.status_code, 200, path)
                    self.assertIn("app", response.text)


if __name__ == "__main__":
    unittest.main()
