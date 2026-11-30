# Cross-encoder rerank between retrieval and evaluation

- Tool/model: Claude Code, claude-opus-5-5. Branch: improve-seniority-matching (uncommitted).
- Objective: add a cross-encoder rerank before the shortlist and measure its effect.

## Changed
- `backend/search/rerank.py` (new): MiniLM-L6 ms-marco cross-encoder via onnxruntime +
  tokenizers (no new dependency), top 200 scored, fused with the hybrid order by
  equal-weight RRF. `RERANKER` env, on by default.
- `backend/search/retrieval.py`: rerank after dedup/location filter, before dismissal and
  seniority ordering and the top-K cut; on model failure keeps the hybrid order and logs.
- `scripts/compare_reranker.py` (new): frozen-label replay; `tests/test_rerank.py` (new).
- `scripts/check.sh`, CI: tests run with `RERANKER=off`. Docs: Architecture §4, DECISIONS
  19 Nov, stack, DEVELOPMENT, `.env.example`.

## Evidence (evaluation manager)
- One labeled pilot pool, 158 jobs (27 strong / 33 not suitable / 22 review excluded).
  AUC 0.35 → 0.49 (CI +0.04 to +0.25); top 25: 5 → 7 strong, 13 → 6 not suitable.
- Settings fixed before measuring; pilot also designed the seniority rule. No held-out.

## Checks
- `./scripts/check.sh` pass (355 Python tests). Live end-to-end search not run (needs
  OpenAI embeddings).

## Next
- Label a held-out profile's pool and rerun `python -m scripts.compare_reranker <id>`.
