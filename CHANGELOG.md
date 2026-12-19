# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Removed

- The cache of the Ollama models in CI. Its save never fit on the runner's disk, and restoring the models would take
  about as long as pulling them, ~70 s. (#84)

## [1.0.0] - 2026-12-19

The first release, and the production refactor of the prototype: a layered package organized in Suites, a Baseline
committed to the repo that changes only through Promotion, and CI that gates, promotes and watches for drift. Its
image is on GHCR as `ghcr.io/calorenzo21/llm-regression-detector`, and #82 shows the gate blocking a degraded prompt
on a real pull request.

### Added

- Suites. A directory under `suites/` declares a Golden dataset, its Scorers, its gate thresholds and its repeats in
  `suite.yaml`, and the Variant main ships in `variant.yaml`. `email-triage` is the reference Suite. (#46)
- The Suite version and the Variant fingerprint: content hashes that decide when a Baseline is comparable and when a
  Candidate run needs Promotion. (#46)
- `gate SUITE`, which gates the Suite's Variant, or another with `--variant`, against its Baseline file. It exits 0 on
  ok or warning, 1 on critical, 2 on a usage error, 3 when Promotion is required and 4 on an infrastructure error.
  (#46)
- `promote SUITE --run RUN_FILE`, the only writer of a Suite's `baseline.json`. It refuses an Incomplete run, a Stale
  run, a critical Run and a Run of another Variant than `variant.yaml`'s. (#47, #57)
- Repeats: every case runs `repeats` times, each repeat a Vote, and the case predicts the majority. A case whose
  repeats disagree is a Flaky case, and a Regression on one can warn but never block (ADR-0003). (#52)
- The Judge as a Scorer the Suite declares, with its rubric, provider and model, on every Run. A drop in the Judge mean
  of 0.3 warns and of 0.6 blocks. (#58)
- The Footprint: latency p50 and p95, tokens and the Estimated cost from the Variant's `price`, reported against the
  Baseline's and never gated. (#48)
- An Anthropic adapter, which a Variant or a Judge selects with `provider: anthropic`. (#49)
- Retries with exponential backoff, jitter and `Retry-After` for timeouts, dropped connections and HTTP 408, 429 and
  5xx. An answer that doesn't parse, names an undeclared category or is a refusal is an Invalid vote, and a Run whose
  retries run out stops with no gate decision and is kept as an Incomplete run. (#57)
- A Markdown report, `reports/<suite>.md`, which `eval.yml` posts as one sticky PR comment and as the job's step
  summary. (#60)
- `drift provider SUITE`, which runs the Baseline's Variant again and alerts on Provider drift, and
  `nightly-drift.yml`, which runs it every night on main and opens or comments on a `drift` issue. (#61)
- `drift promotion SUITE`, which reads the Baselines from the git history of `baseline.json` and alerts on Promotion
  drift (ADR-0006). (#62)
- Promotion by label: the `promote-baseline` label on a PR promotes its Candidate run and commits `baseline.json` to
  the PR branch, pushed with a GitHub App's token so that the new head's checks run (ADR-0005). (#65)
- `db upgrade` and Alembic migrations for Run history, which uses SQLite by default and Postgres by changing only
  `DB__URL`. (#42)
- `--format json` and `--verbose` on every command. (#43)
- A Docker image that runs as a non-root user and holds no Suite, and `compose.yaml`, which adds Postgres for Run
  history. (#51)
- `release.yml`, which on a version tag publishes the image to GHCR for linux/amd64 and linux/arm64, tagged with the
  version and `latest`, and creates the GitHub Release with the version's section of this file as its notes. (#83)
- `ci.yml`, which runs lint, mypy strict, the tests with an 85% coverage floor, a gitleaks scan of the PR's commits
  for secrets and the Docker image on every PR, and a Makefile with `setup`, `lint`, `format`, `typecheck` and `test`.
  (#36, #37, #45, #51, #68)
- The MIT licence, declared in the package's metadata and shipped in the Docker image. (#68)
- A ruleset on `main`, kept in `.github/rulesets/protect-main.json`: a change merges only through a PR whose lint,
  tests, secrets, image and eval checks pass, with no approval required and no bypass, and `main` can't be
  force-pushed or deleted. (#78, #79, #80)
- Typed settings in groups (`LLM__`, `JUDGE__`, `DB__`, `SLACK__`), with LLM timeouts and concurrency, and a
  `.env.example` that explains each one. (#39, #52)
- `scripts/compare_golden_labels.py`, which checks that a rewritten Golden dataset keeps every case's labels. (#63)
- Architecture decision records 0001 to 0006 (#1, #41, #62, #65), and a glossary of the domain's terms.

### Changed

- The package is split into layers (`cli`, `composition`, `services`, `reporting`, `clients`, `repositories`,
  `domain`, `db`), and import-linter enforces the direction of their imports (ADR-0001). (#40, #41)
- The CLI moves from argparse to Typer. Its output is in English, with Rich on stdout and logs on stderr. (#43)
- A critical Gate status exits 1 instead of 2, and exit 2 now means a usage error. (#46, #47)
- The Golden dataset and the prompts move from `data/` and `prompts/` to `suites/email-triage/`, and the Baseline from
  `baselines/baseline.json` to `suites/email-triage/baseline.json`. (#46, #47)
- The Golden dataset, the prompts and the Judge's rubric are in English. Every case keeps its labels, and
  `email-triage`'s Baseline is a Run of the English Suite on CI's runner. (#63, #70)
- `email-triage` runs each case once: at temperature 0 its Ollama Variant gives the same answer on every repeat. (#54)
- The regression gate in CI, `eval.yml`, runs on every PR whatever paths it touches, and on demand with
  `workflow_dispatch`. The path filter moves inside the job, so the check always reports: a PR that changes no Suite,
  prompt, LLM code or dependency passes with "No evaluation needed", and one that does waits 18-35 minutes for the
  job: Ollama's setup, then a Run on the runner's CPU. (#56, #60, #78)
- `OLLAMA_HOST` and `SLACK_WEBHOOK_URL` are now `LLM__OLLAMA_HOST` and `SLACK__WEBHOOK_URL`. (#39)
- A Suite's files declare the models: the Variant's in `variant.yaml` and the Judge's in `suite.yaml`. Promotion
  drift's window and threshold move to `promotion_drift` in `suite.yaml`. The CLI warns when a variable it no longer
  reads is set. (#39, #58, #62)

### Removed

- The `run`, `compare-baseline` and `export-baseline` commands, and their `--prompt`, `--dataset`, `--model` and
  `--judge` options: `gate` and `promote` replace them. (#47)
- The `drift` command's moving average over Run history: `drift promotion` replaces it. (#62)
- The deliberately degraded prompt, which no Variant used. (#67)

### Fixed

- The CI gate never blocked: the eval job piped the CLI into `tee` without `pipefail`, which swallowed the critical
  exit code. (#37)
- The gate compared a Run with the last stored Run, whatever machine, model or Golden dataset produced it. It now
  compares with the Suite's committed Baseline. (#46)
- The committed Baseline was a Run of a deliberately degraded prompt. `promote` replaced it with a Run of the Variant
  main ships. (#47)
- A Golden dataset change passed with exit 0. It now changes the Suite version, and the gate exits 3 until a Run is
  promoted. (#46)
- `OLLAMA_HOST` in `.env` was ignored, because the Ollama client was built before `.env` loaded. (#39)
- The LLM calls had no timeout, so a stuck provider could hang CI. (#39)
- One failing case lost the whole Run. (#57)
- Run history ran its DDL on every connection and never closed its connections. (#42)

[Unreleased]: https://github.com/calorenzo21/llm-regression-detector/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/calorenzo21/llm-regression-detector/releases/tag/v1.0.0
