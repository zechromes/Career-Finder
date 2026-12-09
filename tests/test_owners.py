"""Searches and saved profiles belong to the browser that created them."""

import os
import tempfile
from collections import defaultdict, deque
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from backend import app as web, owners, runs
from backend.profiles import service as profiles_service, storage
from backend.schemas.resume import ResumeProfile

PROFILE = ResumeProfile(name="Candidate", headline="Engineer", profile="Builds APIs")


class OwnershipTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for item in (
            patch.object(storage, "PROFILES_DIR", root / "profiles"),
            patch.object(runs, "RUNS_DIR", root / "runs"),
            patch.object(runs, "RUNS", {}),
            patch.object(runs, "RUN_CONTEXTS", {}),
            # Keep these requests out of the shared per-client rate limit.
            patch.object(runs, "RATE_WINDOWS", defaultdict(deque)),
            patch.dict(os.environ),
        ):
            item.start()
            self.addCleanup(item.stop)
        os.environ.pop("CAREER_SINGLE_USER", None)
        # Two browsers: each TestClient keeps its own cookie jar.
        self.alice, self.bob = TestClient(web.app), TestClient(web.app)

    def save_profile(self, client, **extra):
        body = {"name": "Resume", "profile": PROFILE.model_dump(), **extra}
        return client.post("/api/profiles", json=body)

    def test_cookie_is_http_only_and_lax(self):
        cookie = self.alice.get("/api/profiles").headers["set-cookie"]
        self.assertIn(f"{owners.COOKIE}=", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=lax", cookie)
        # The test server is plain HTTP, where a Secure cookie would be dropped.
        self.assertNotIn("Secure", cookie)

    def test_profiles_are_private_to_their_browser(self):
        saved = self.save_profile(self.alice)
        self.assertEqual(saved.status_code, 201, saved.text)
        self.assertNotIn("owner", saved.json())
        profile_id = saved.json()["id"]

        self.assertEqual(self.bob.get("/api/profiles").json(), [])
        body = {"name": "Taken", "profile": PROFILE.model_dump()}
        for response in (
            self.bob.put(f"/api/profiles/{profile_id}", json=body),
            self.bob.get(f"/api/profiles/{profile_id}/resume"),
            self.bob.post(f"/api/profiles/{profile_id}/searches"),
            self.bob.delete(f"/api/profiles/{profile_id}"),
        ):
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["detail"], owners.NOT_AVAILABLE)

        listed = self.alice.get("/api/profiles").json()
        self.assertEqual([item["id"] for item in listed], [profile_id])
        self.assertNotIn("owner", listed[0])
        # An edit keeps the owner, so Bob is still locked out afterwards.
        self.assertEqual(
            self.alice.put(f"/api/profiles/{profile_id}", json=body).status_code, 200
        )
        self.assertEqual(self.bob.get("/api/profiles").json(), [])

    def test_searches_are_private_to_their_browser(self):
        profile_id = self.save_profile(self.alice).json()["id"]
        run_id = self.alice.post(f"/api/profiles/{profile_id}/searches").json()["runId"]

        for path in (
            f"/api/searches/{run_id}",
            f"/api/runs/{run_id}",
            f"/api/searches/{run_id}/actions",
            f"/api/searches/{run_id}/exports/relevant_jobs.xlsx",
        ):
            self.assertEqual(self.bob.get(path).status_code, 404, path)
        self.assertEqual(self.bob.delete(f"/api/searches/{run_id}").status_code, 404)
        self.assertEqual(self.save_profile(self.bob, source_run_id=run_id).status_code, 404)
        self.assertIn(run_id, runs.RUNS)

        snapshot = self.alice.get(f"/api/searches/{run_id}")
        self.assertEqual(snapshot.status_code, 200)
        self.assertNotIn("owner", snapshot.json())

    def test_data_without_an_owner_needs_single_user_mode(self):
        run_id = "c" * 32
        runs.RUNS[run_id] = {"id": run_id, "created_at": time.time(), "status": "complete"}
        self.assertEqual(self.alice.get(f"/api/searches/{run_id}").status_code, 404)
        os.environ["CAREER_SINGLE_USER"] = "1"
        self.assertEqual(self.alice.get(f"/api/searches/{run_id}").status_code, 200)

    def test_background_autosave_keeps_the_run_owner(self):
        run_id = "d" * 32
        (runs.RUNS_DIR / run_id).mkdir(parents=True)
        (runs.RUNS_DIR / run_id / "resume.pdf").write_bytes(b"%PDF-1.4 synthetic")
        runs.RUNS[run_id] = {
            "id": run_id,
            "owner": "owner-hash",
            "created_at": time.time(),
            "status": "complete",
            "profile": PROFILE.model_dump(),
        }
        # Called with no request, as the search worker does.
        profiles_service.save_completed_search_profile(run_id)
        self.assertEqual(storage.list_profiles(), [])
        with owners.acting_as("owner-hash"):
            self.assertEqual(len(storage.list_profiles()), 1)


if __name__ == "__main__":
    unittest.main()
