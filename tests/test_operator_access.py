"""Cache settings and the pipeline playground are for the server's operator only."""

import os
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend import operator_access
from backend.app import app

TOKEN = "synthetic-operator-token"
PATHS = (
    ("get", "/api/settings/cache"),
    ("delete", "/api/settings/cache"),
    ("delete", "/api/settings/cache/job_index"),
    ("get", "/api/playground/ingestion/progress"),
    ("post", "/api/playground/queries"),
)


class OperatorAccessTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"ADMIN_TOKEN": TOKEN})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CAREER_SINGLE_USER", None)
        self.client = TestClient(app)

    def assert_locked(self, headers=None):
        for method, path in PATHS:
            response = getattr(self.client, method)(path, headers=headers or {})
            self.assertEqual(response.status_code, 403, path)
            self.assertEqual(response.json()["detail"], operator_access.LOCKED)

    def test_visitors_without_the_token_are_refused(self):
        self.assert_locked()
        self.assert_locked({operator_access.HEADER: "wrong-token"})

    def test_no_configured_token_locks_everyone_out(self):
        os.environ.pop("ADMIN_TOKEN")
        self.assert_locked({operator_access.HEADER: ""})

    def test_operator_token_and_single_user_mode_unlock(self):
        with patch("backend.cache.status", return_value=[]):
            unlocked = self.client.get(
                "/api/settings/cache", headers={operator_access.HEADER: TOKEN}
            )
            self.assertEqual(unlocked.status_code, 200)
            os.environ["CAREER_SINGLE_USER"] = "1"
            self.assertEqual(self.client.get("/api/settings/cache").status_code, 200)

    def test_visitor_features_stay_open(self):
        self.assertEqual(self.client.get("/api/settings/keys").status_code, 200)
        self.assertEqual(self.client.get("/api/profiles").status_code, 200)


if __name__ == "__main__":
    unittest.main()
