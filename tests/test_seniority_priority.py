"""Seniority preference changes shortlist order without removing the wider pool."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from langchain_core.documents import Document
from backend.search.matching.retrieval import retrieve_relevant_jobs
from backend.evaluation.candidate_fit import (
    posting_exceeds_candidate_level,
    stated_experience_years,
    title_exceeds_candidate_level,
)
from backend.schemas.contracts import Preferences


class SeniorityPriorityTests(unittest.TestCase):
    def retrieve(self, profile, k, senior_text="Python"):
        docs = [
            Document(
                page_content=senior_text if title == "Senior Developer" else "Python",
                metadata={"title": title, "url": str(index)},
            )
            for index, title in enumerate(
                [
                    "Senior Developer",
                    "Graduate Developer",
                    "Developer",
                    "Junior/Senior Developer",
                ]
            )
        ]
        store = MagicMock()
        store._collection.count.return_value = len(docs)
        store.similarity_search.return_value = docs
        with patch.dict(
            "sys.modules",
            {
                "langchain_chroma": SimpleNamespace(
                    Chroma=MagicMock(return_value=store)
                ),
                "langchain_openai": SimpleNamespace(OpenAIEmbeddings=MagicMock()),
            },
        ):
            return [
                d.metadata["title"]
                for d in retrieve_relevant_jobs(
                    "profile", top_k=k, candidate_profile=profile
                )
            ]

    def test_prioritizes_before_shortlisting_and_keeps_senior_fallback(self):
        profile = {"career_level": "graduate"}
        # Check the expected behavior: prioritizes before shortlisting and keeps senior fallback.
        self.assertEqual(self.retrieve(profile, 2), ["Graduate Developer", "Developer"])
        self.assertEqual(
            self.retrieve(profile, 0),
            [
                "Graduate Developer",
                "Developer",
                "Junior/Senior Developer",
                "Senior Developer",
            ],
        )
        self.assertEqual(self.retrieve(profile, 4)[-1], "Senior Developer")

    def test_mid_level_profile_demotes_senior_titles_only_with_stated_years(self):
        profile = {"career_level": "mid", "years_of_experience": 2}
        self.assertEqual(
            self.retrieve(profile, 2), ["Senior Developer", "Graduate Developer"]
        )
        self.assertEqual(
            self.retrieve(profile, 2, "Minimum of 5 years of Python experience."),
            ["Graduate Developer", "Developer"],
        )
        self.assertTrue(
            posting_exceeds_candidate_level("Head of AI", "Python", profile=profile)
        )

    def test_stated_years_ignore_company_age_and_tenure(self):
        for text, years in [
            ("5+ years building production services", 5),
            ("Minimum of 3 years in a similar role", 3),
            ("3-5 years of commercial experience", 3),
            ("Experience: at least 4 years with Python", 4),
            ("We were founded 15 years ago and have 20 years in business.", None),
            ("Over the last 20+ years, our company has been honored with awards.", None),
            ("A firm with 30+ years of history needs 4+ years of Python.", 4),
            ("Over 5 years of experience with Go", 5),
            ("Graduate role, no experience needed.", None),
        ]:
            with self.subTest(text=text):
                self.assertEqual(stated_experience_years(text), years)

    def test_explicit_all_and_unknown_experience_preserve_order(self):
        # Check the expected behavior: explicit all and unknown experience preserve order.
        self.assertEqual(
            self.retrieve(None, 2), ["Senior Developer", "Graduate Developer"]
        )
        self.assertEqual(
            self.retrieve({"career_level": "unknown"}, 2),
            ["Senior Developer", "Graduate Developer"],
        )
        self.assertEqual(Preferences(queries=["Developer"]).seniority, "auto")
        self.assertEqual(
            Preferences(queries=["Developer"], seniority="any").seniority, "any"
        )

    def test_mixed_and_unknown_titles_are_not_demoted(self):
        for title in [
            "Junior/Senior Engineer",
            "Developer",
            "Graduate Engineer",
            "Entry-level intern",
        ]:
            self.assertFalse(
                title_exceeds_candidate_level(
                    title, profile={"career_level": "graduate"}
                )
            )
        # Check the expected behavior: mixed and unknown titles are not demoted.
        self.assertTrue(
            title_exceeds_candidate_level(
                "Senior Engineer", profile={"years_of_experience": 0}
            )
        )
        self.assertFalse(
            title_exceeds_candidate_level(
                "Senior Engineer", profile={"years_of_experience": None}
            )
        )


class DescriptionYearsTests(unittest.TestCase):
    """Experiment: neutral titles that state more years than the profile move down."""

    PROFILE = {"career_level": "entry", "years_of_experience": 1}

    def test_neutral_title_with_excess_stated_years_is_above_level_only_when_on(self):
        text = "Software Engineer. 3-5 years of experience with Python required."
        self.assertFalse(posting_exceeds_candidate_level("AI Engineer", text, profile=self.PROFILE))
        self.assertTrue(
            posting_exceeds_candidate_level(
                "AI Engineer", text, profile=self.PROFILE, description_years=True
            )
        )

    def test_unstated_or_unknown_years_never_move_a_neutral_title(self):
        on = dict(description_years=True)
        self.assertFalse(
            posting_exceeds_candidate_level("AI Engineer", "Python and SQL.", profile=self.PROFILE, **on)
        )
        self.assertFalse(
            posting_exceeds_candidate_level(
                "AI Engineer", "5+ years of Python.", profile={"career_level": "entry"}, **on
            )
        )

    def test_retrieval_moves_them_down_without_removing_them(self):
        docs = [
            Document(page_content="5+ years of Python.", metadata={"title": "AI Engineer", "url": "0"}),
            Document(page_content="Python.", metadata={"title": "AI Developer", "url": "1"}),
        ]
        store = MagicMock()
        store._collection.count.return_value = len(docs)
        store.similarity_search.return_value = docs
        modules = {
            "langchain_chroma": SimpleNamespace(Chroma=MagicMock(return_value=store)),
            "langchain_openai": SimpleNamespace(OpenAIEmbeddings=MagicMock()),
        }
        titles = {}
        for on in (False, True):
            with patch.dict("sys.modules", modules):
                titles[on] = [
                    doc.metadata["title"]
                    for doc in retrieve_relevant_jobs(
                        "profile", top_k=0, candidate_profile=self.PROFILE, description_years=on
                    )
                ]
        self.assertEqual(titles[False], ["AI Engineer", "AI Developer"])
        self.assertEqual(titles[True], ["AI Developer", "AI Engineer"])


class RetrievalFixTests(unittest.TestCase):
    """Automatic keeps moved-down jobs in evaluation; any profile with years uses the
    description rule; the reranker can be switched per call."""

    def retrieve(self, docs, **kwargs):
        store = MagicMock()
        store._collection.count.return_value = len(docs)
        store.similarity_search.return_value = docs
        modules = {
            "langchain_chroma": SimpleNamespace(Chroma=MagicMock(return_value=store)),
            "langchain_openai": SimpleNamespace(OpenAIEmbeddings=MagicMock()),
        }
        with patch.dict("sys.modules", modules):
            return [doc.metadata["title"] for doc in retrieve_relevant_jobs("profile", **kwargs)]

    @staticmethod
    def doc(title, text="Python."):
        return Document(page_content=text, metadata={"title": title, "url": title})

    def test_automatic_cut_reorders_but_never_pushes_a_job_out(self):
        # 205 jobs: Automatic evaluates the top 100. The senior job ranks first.
        docs = [self.doc("Senior Developer")] + [self.doc(f"Developer {i}") for i in range(204)]
        profile = {"career_level": "graduate"}
        shortlist = self.retrieve(docs, top_k=-1, candidate_profile=profile, use_rerank=False)
        self.assertEqual(len(shortlist), 100)
        # Moved to the end of the evaluated 100, not to the end of the pool.
        self.assertEqual(shortlist[-1], "Senior Developer")
        # A Top 15 the user chose still fills with jobs at their level first.
        self.assertNotIn(
            "Senior Developer",
            self.retrieve(docs, top_k=15, candidate_profile=profile, use_rerank=False),
        )

    def test_description_years_also_applies_to_mid_level_profiles(self):
        docs = [self.doc("AI Engineer", "8+ years of Python."), self.doc("AI Developer")]
        profile = {"career_level": "mid", "years_of_experience": 4}
        kwargs = dict(top_k=0, candidate_profile=profile, use_rerank=False)
        self.assertEqual(self.retrieve(docs, description_years=False, **kwargs)[0], "AI Engineer")
        self.assertEqual(self.retrieve(docs, description_years=True, **kwargs)[0], "AI Developer")

    def test_reranker_can_be_switched_per_call(self):
        from backend.search.matching import rerank

        docs = [self.doc("A"), self.doc("B")]
        with patch.object(rerank, "rerank", side_effect=lambda q, items, text: items[::-1]) as call:
            self.assertEqual(self.retrieve(docs, top_k=0, use_rerank=False), ["A", "B"])
            call.assert_not_called()
            self.assertEqual(self.retrieve(docs, top_k=0, use_rerank=True), ["B", "A"])
