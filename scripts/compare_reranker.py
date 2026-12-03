"""Compare the frozen hybrid ranking with and without the cross-encoder rerank.

Replays a labeled dataset's saved relevance order (relevance.json), applies the same
seniority step and per-search shortlist cut as retrieval, and scores each shortlist
with human labels: strong_match = good, not_suitable = not good, review = unlabeled.
Runs the cross-encoder locally; makes no provider calls. Prints job titles only.

Usage: python scripts/compare_reranker.py [dataset_id] [--k 25 50 100]
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.paths import REVIEW_DATASETS_DIR
from backend.evaluation.candidate_fit import (
    experience_context,
    posting_exceeds_candidate_level,
)
from backend.search.matching import rerank
from backend.search.matching.embedding_text import job_embedding_text, profile_embedding_text
from scripts.measure_matching import measure

# Fixed before looking at results; the others show sensitivity, not a tuned choice.
VARIANTS = [("hybrid (current)", 0), ("+ rerank w=1 (proposed)", 1.0), ("+ rerank w=0.5", 0.5), ("+ rerank w=2", 2.0), ("rerank only", None)]


def load(identifier):
    if identifier is None:
        identifier = next(p.parent.name for p in sorted(REVIEW_DATASETS_DIR.glob("*/relevance.json")))
    folder = REVIEW_DATASETS_DIR / identifier
    dataset = json.loads((folder / "dataset.json").read_text())
    reviews = json.loads((folder / "reviews.json").read_text())["jobs"]
    relevance = json.loads((folder / "relevance.json").read_text())
    fits = {key: row["fit"] for key, row in reviews.items() if row.get("fit") and not row.get("ai_assisted")}
    return dataset, fits, relevance["searches"]


def pairwise_auc(order, fits):
    """Share of (strong, not_suitable) pairs ranked the right way round; 0.5 is random."""
    position = {job: index for index, job in enumerate(order)}
    good = [position[j] for j in order if fits.get(j) == "strong_match"]
    bad = [position[j] for j in order if fits.get(j) == "not_suitable"]
    pairs = [(g, b) for g in good for b in bad]
    return sum(g < b for g, b in pairs) / len(pairs) if pairs else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", nargs="?")
    parser.add_argument("--k", type=int, nargs="+", default=[25, 50, 100])
    args = parser.parse_args()
    dataset, fits, searches = load(args.dataset)
    jobs = {job["id"]: job for job in dataset["jobs"]}
    profile = dataset["profile"]
    context = profile_embedding_text(profile)
    level_first = experience_context(context, profile)[1]
    over_level = {
        key: posting_exceeds_candidate_level(job["title"], job["description"], context, profile)
        for key, job in jobs.items()
    }
    labels = {key: fit == "strong_match" for key, fit in fits.items() if fit != "review"}
    pool = sorted({job for order in searches for job in order})
    relevance = dict(zip(pool, rerank.scores(context, [job_embedding_text(jobs[j]) for j in pool])))

    print(f"Pool {len(pool)} jobs in {len(searches)} searches; labels: {sum(labels.values())} strong, "
          f"{len(labels) - sum(labels.values())} not suitable, {sum(f == 'review' for f in fits.values())} review (excluded). "
          f"Seniority step applied: {level_first}. Model: {rerank.MODEL}\n")
    results = {}
    for name, weight in VARIANTS:
        orders = []
        for order in searches:
            if weight is None:
                ranked = sorted(order, key=lambda j: -relevance[j])
            elif weight:
                ranked = rerank.fuse(order, [relevance[j] for j in order[: rerank.LIMIT]], weight)
            else:
                ranked = list(order)
            orders.append(ranked)
        auc = [pairwise_auc(o, fits) for o in orders]
        row = {"auc": auc}
        for k in args.k:
            shortlist = []
            for ranked in orders:
                if level_first:
                    ranked = sorted(ranked, key=lambda j: over_level[j])  # stable, as in retrieval
                shortlist.extend(j for j in ranked[:k] if j not in shortlist)
            report = measure([{"query_id": name, "labels": labels, "shortlist": shortlist,
                               "predicted_strong": shortlist, "pool": pool}])[0]
            row[k] = (shortlist, report)
        results[name] = row

    k_cols = "".join(f" | recall@{k} | prec@{k} | size@{k}" for k in args.k)
    print(f"| variant | AUC (per search){k_cols} |")
    print("|---|---|" + "---|---|---|" * len(args.k))
    for name, row in results.items():
        cells = "".join(
            f" | {row[k][1]['observed_recall_at_k']:.2f} | {row[k][1]['strong_match_precision_on_labeled']:.2f} | {len(row[k][0])}"
            for k in args.k)
        print(f"| {name} | {' / '.join(f'{a:.2f}' for a in row['auc'] if a is not None)}{cells} |")

    base, proposed = results[VARIANTS[0][0]], results[VARIANTS[1][0]]
    for k in args.k:
        gained = [j for j in proposed[k][0] if j not in base[k][0] and j in labels]
        lost = [j for j in base[k][0] if j not in proposed[k][0] and j in labels]
        if gained or lost:
            print(f"\nTop {k}: labeled jobs the proposed rerank adds / removes")
            for sign, keys in (("+", gained), ("-", lost)):
                for j in keys:
                    print(f"  {sign} {'STRONG' if labels[j] else 'not suitable':12} {jobs[j]['title'][:70]}")


if __name__ == "__main__":
    main()
