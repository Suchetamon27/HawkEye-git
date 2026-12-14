# AI coding agent rules

1. Work on one phase per branch or pull request. Never rewrite a passing module
   without evidence of a defect.
2. Inspect existing files before modifying anything.
3. Never fabricate metrics, datasets, or mock ML predictions. Predictions must
   come from trained artifacts.
4. Do not introduce paid APIs, GPU dependencies, databases, or heavy packages
   that could exceed Render Free's 512 MB RAM limit.
5. Keep GitHub integration read-only. Use a fine-grained PAT through the
   server-side `GITHUB_TOKEN` environment variable; never commit secrets.
6. Before marking work complete, run Pytest, Vitest, and the Vite production
   build.
