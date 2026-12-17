# AI coding agent rules

1. Work on one phase per branch or pull request. Never rewrite a passing module
   without evidence of a defect.
2. Inspect existing files before modifying anything.
3. Never fabricate metrics, datasets, or mock ML predictions. Predictions must
   come from trained artifacts.
4. Do not introduce paid APIs, GPU dependencies, or heavy packages that could
   exceed Render Free's 512 MB RAM limit. *Amended by the owner for the
   approved-automation work:* a database is required for the approval state
   machine and audit trail. It stays zero-cost — SQLite by default, PostgreSQL
   only when `DATABASE_URL` is set. Do not add Docker.
5. *Amended by the owner for the approved-automation work:* GitHub writes are
   permitted **only** through the approval-gated executor (see
   `docs/APPROVED_AUTOMATION_DESIGN.md`). The pre-existing `GITHUB_TOKEN` read
   path stays read-only and is never used to mutate anything. Every write needs
   an explicit, unexpired, per-action maintainer approval; the allowlist is
   `add_label` and `post_comment`; closing, assigning, marking duplicate,
   locking, merging and deleting comments remain prohibited in code and in the
   GitHub App's permissions. Never commit secrets.
6. Never let an LLM classify, score priority, or authorise a GitHub call. The
   calibrated LinearSVC artifact, its threshold and the abstention policy are
   frozen; the priority score is a documented weighted heuristic and must not be
   described as a trained or validated model. Do not claim duplicate-retrieval
   quality (the curated set is unverified).
7. Before marking work complete, run Pytest, Vitest, and the Vite production
   build. If you changed a documented behaviour, update `docs/API_CONTRACT.md`
   and `docs/SECURITY_MODEL.md` in the same commit — the docs are described as
   matching the implementation.
