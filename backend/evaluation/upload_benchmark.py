"""Score resume-intake runs for the playground benchmark; no model calls.

Each metric is a number so means are rates: 1.0 = yes, 0.0 = no, None = not measured.
"""

import statistics

from backend.evaluation import upload_check


def _skills(values):
    return {value.strip().casefold() for value in values if value.strip()}


def score(profile, label=None, baseline=None):
    """Accuracy against hand labels, label-free checks, and agreement with the baseline."""
    check = upload_check.check(profile)
    result = dict(
        missing_fields=len(check["missing_fields"]),
        unsupported_entries=len(check["unsupported_entries"]),
        skills_not_in_resume=len(check["skills_not_in_resume"]),
        years_flagged=float(bool(check["years_check"])),
    )
    label = label or {}
    years = profile.years_of_experience
    if label.get("years_of_experience") is not None:
        # Null years where years are labelled is a miss, not zero error.
        result["years_error"] = None if years is None else round(abs(years - label["years_of_experience"]), 2)
        result["years_null"] = float(years is None)
    if label.get("career_level"):
        result["level_correct"] = float(profile.career_level == label["career_level"])
    if label.get("work_entries") is not None:
        result["work_entries_error"] = abs(len(profile.work_history) - label["work_entries"])
    if label.get("education_entries") is not None:
        result["education_entries_error"] = abs(len(profile.education) - label["education_entries"])
    if label.get("tech_skills"):
        expected, found = _skills(label["tech_skills"]), _skills(profile.tech_skills)
        result["skill_recall"] = round(len(expected & found) / len(expected), 3)
        result["skill_precision"] = round(len(expected & found) / len(found), 3) if found else None
    if baseline is not None:
        a, b = _skills(baseline.tech_skills), _skills(profile.tech_skills)
        result["agrees_level"] = float(profile.career_level == baseline.career_level)
        result["agrees_years"] = float(years == baseline.years_of_experience)
        result["skill_jaccard"] = round(len(a & b) / len(a | b), 3) if a | b else 1.0
    return result


def _mean(values):
    values = [v for v in values if v is not None]
    return round(statistics.mean(values), 3) if values else None


def summarize(runs):
    """One row per configuration, in first-run order: latency, success and metric means."""
    groups = {}
    for run in runs:
        groups.setdefault(run["config"], []).append(run)
    rows = []
    for config, group in groups.items():
        ok = [run for run in group if run["ok"]]
        seconds = sorted(run["latency"]["total_seconds"] for run in ok)
        keys = sorted({key for run in ok for key in run["metrics"]})
        rows.append(dict(
            config=config,
            runs=len(group),
            success_rate=round(len(ok) / len(group), 3),
            fell_back=sum(run["note"].startswith("current pipeline") for run in group),
            median_seconds=statistics.median(seconds) if seconds else None,
            p90_seconds=seconds[min(len(seconds) - 1, int(0.9 * len(seconds)))] if seconds else None,
            max_seconds=seconds[-1] if seconds else None,
            metrics={key: _mean(run["metrics"].get(key) for run in ok) for key in keys},
        ))
    return rows
