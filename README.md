# LLM Regression Detector

A regression gate for LLM features, run as a CLI in CI. It scores every prompt or model change against a
hand-labeled Golden dataset, compares the result case by case with the last approved Run (the Baseline), and blocks
the merge when something regressed, even when overall accuracy went up.

The reference Suite, `email-triage`, sorts customer support emails into four categories and summarizes each one. It
runs on local models through [Ollama](https://ollama.com), so neither CI nor a local Run needs an API key. A Variant or
a Judge can also run on Claude through the Anthropic API.

**Why case by case:** during development, on the first version of this Suite, a prompt change raised overall accuracy
by 2.5 points while the `general` category fell 40 points, with 2 Regressions hidden behind 3 Improvements. A gate
that reads only the overall number would have approved it. This one blocks it as a Category collapse
([ADR-0004](docs/adr/0004-block-even-when-overall-accuracy-rises.md)).

## See it block a pull request

**Demo PR: [#82](https://github.com/calorenzo21/llm-regression-detector/pull/82).** It changes only `email-triage`'s
Variant, pointing it at a one-line prompt. CI's gate blocks it with a critical Gate status: overall accuracy drops 10
points, and `general` drops 40 in a Category collapse. Its sticky comment lists the Signals that triggered, and main's
ruleset keeps it from merging. It is never merged.

## How it works

1. A pull request changes the **Variant**: the prompt, provider, model and parameters in
   `suites/email-triage/variant.yaml`.
2. `regression-detector gate email-triage` runs that Variant over the Golden dataset as a **Candidate run**. Each case
   runs `repeats` times, and each repeat is a **Vote** for a category. The **Judge**, an LLM with a rubric, grades
   each case's summary from 1 to 5.
3. The gate diffs the Candidate run with the committed **Baseline**, `suites/email-triage/baseline.json`, case by case
   and category by category, and decides a **Gate status**: ok, warning or critical.
4. It writes a Markdown report (the PR comment), an HTML report (every case in detail) and a JSON report (the Run
   file), stores the Run in Run history, and exits with a code CI acts on.
5. A pull request that changes the Variant needs **Promotion**: the `promote-baseline` label makes CI commit the
   Candidate run as the new `baseline.json`, so the Variant and its Baseline are reviewed and merged together
   ([ADR-0002](docs/adr/0002-baselines-live-in-the-repo.md)).
6. A nightly job on main looks for drift that no single pull request shows: **Provider drift**, an unchanged Variant
   whose results change, and **Promotion drift**, a decline across successive Baselines. Drift alerts but never blocks.

[GLOSSARY.md](GLOSSARY.md) defines the terms in bold, and the code, the reports and this README use them with exactly
those meanings.

## How the gate decides

A **Signal** is a gate rule that a comparison triggered. The Gate status is the most severe status its Signals raise,
or ok when none triggers. Each Suite sets its thresholds in `suite.yaml`; these are the defaults, which `email-triage`
uses:

| Signal | Warning | Critical |
|---|---|---|
| Overall accuracy drop | more than `warning: 3` points | more than `critical: 8` points |
| Category collapse: one category's accuracy drop | | more than `category_collapse: 25` points, even when overall accuracy rises |
| Regressions: cases that passed in the Baseline and fail now | any, even when the net delta is positive | |
| Judge mean drop, on its 1-5 scale | `judge_mean_warning: 0.3` or more | `judge_mean_critical: 0.6` or more, even when every case passes |

- **Resolution.** With 40 cases, one case is 2.5 points of overall accuracy. `general` has 5 cases, so one case is 20
  points there, which is why a Category collapse takes more than one.
- **Repeats and Flaky cases.** Hosted models aren't deterministic even at temperature 0, so every Run, Baselines
  included, can run each case several times ([ADR-0003](docs/adr/0003-repeat-cases-and-tolerate-flaky-regressions.md)).
  A case predicts the category most of its Votes chose, and a case with no majority fails. A case whose repeats
  disagree is a **Flaky case**. A Regression on a Flaky case in either Run can raise the Gate status to warning, never
  to critical: when an overall drop or a Category collapse passes its critical threshold only through Flaky cases, it
  warns instead, and the report says so. `repeats` defaults to 3; `email-triage` declares 1, because its Ollama
  Variant at temperature 0 answers the same every time and each repeat adds 40 calls on CI's CPU.
- **The Judge.** The category is scored by exact match, but a summary has no exact answer, so the Judge grades it
  against the expected one. It grades one summary per case and Run: that of the first repeat that voted for the
  case's majority category. A case with no majority, or whose grade doesn't parse, stays unscored, and the **Judge
  mean** is taken over the scored cases. `email-triage`'s Judge runs on another model than its Variant, so no model
  grades its own wording.
- **Invalid votes.** An answer that doesn't parse, names a category the Suite doesn't declare, or is a refusal is an
  Invalid vote: it counts against its case, and the Run goes on. The gate lists the cases that got one.
- **Footprint.** Latency p50 and p95, total tokens and the Estimated cost are reported against the Baseline's, and never
  change the Gate status. The Estimated cost comes from the `price` in `variant.yaml`.
- **Promotion required.** There is nothing to gate against when the Suite has no Baseline, when `baseline.json` has a
  schema this version doesn't read, or when the Baseline is of another **Suite version** (its Golden dataset or Scorers
  changed). A Candidate run of another **Variant fingerprint** than the Baseline's is compared, but it can't pass until
  it is promoted, unless it is critical.
- **Provider failures.** Timeouts, dropped connections and HTTP 408, 429 and 5xx are retried with exponential backoff
  and jitter, and a `Retry-After` from the provider replaces the backoff. When the retries run out, the Run stops with
  no gate decision: what it scored is kept as an **Incomplete run**, in `reports/<suite>.json` and in Run history,
  and `reports/<suite>.md` says what stopped it. `promote` refuses it.

### Exit codes

CI acts on the exit code alone.

| Exit | `gate` | `promote` | `drift provider`, `drift promotion` |
|---|---|---|---|
| 0 | ok or warning: passes | promoted | checked, whatever it found: drift never blocks |
| 1 | critical: the merge is blocked | refused: an Incomplete run, a Stale run, a Run of another Variant than `variant.yaml`'s, or a critical one | |
| 2 | usage error: bad arguments, settings or Suite files | usage error: a bad Run file, Suite or settings | usage error, including a Baseline that isn't comparable (`provider`) or a shallow clone (`promotion`) |
| 3 | Promotion required | | |
| 4 | infrastructure error: no gate decision | the Baseline file couldn't be written, or the command crashed | infrastructure error, or an alert Slack didn't take |

Critical takes precedence over Promotion required. `history` and `db upgrade` exit 1 on an error and 2 on bad
arguments. Every command takes `--format json`, which leaves only JSON on stdout, and `--verbose`; logs always go to
stderr.

## Quickstart

Clone the repo, and run every command from its root:

```bash
git clone https://github.com/calorenzo21/llm-regression-detector.git
cd llm-regression-detector
```

### Local, with Ollama

You need [uv](https://docs.astral.sh/uv/) and [Ollama](https://ollama.com). uv installs Python 3.12 if you don't have
it.

```bash
uv sync                                                  # Python 3.12 and the locked dependencies
ollama pull qwen2.5:7b                                   # the Variant's model
ollama pull llama3.2:3b                                  # the Judge's model
uv run regression-detector db upgrade                    # creates Run history in results/eval.db
uv run regression-detector gate email-triage             # gates variant.yaml against baseline.json
uv run regression-detector history                       # the stored Runs
uv run regression-detector drift promotion email-triage  # the trend of the Baselines in git
```

`gate` prints the Candidate run against its Baseline: accuracy by category, the Judge mean, the Footprint,
Regressions, Improvements and Flaky cases, then the Gate status and its Signals. It writes
`reports/email-triage.{md,html,json}` and exits 0 for ok or warning. A Run of the 40 cases and their Judge calls takes
about 50 seconds on an Apple M5 Pro.

A local Run can differ from CI's: at temperature 0 the same model can still answer differently on different hardware.
On the same commit, a local Run scored 92.50% and CI's 90.00%, so a gate on your machine may list Regressions or
Improvements against a Baseline promoted from CI.

### With Anthropic

A Variant or a Judge with `provider: anthropic` runs on the Anthropic API and needs `LLM__ANTHROPIC_API_KEY`. To gate
Claude Haiku 5.5 against the same Baseline without changing the committed Variant, write a second Variant file and
pass it with `--variant`:

```bash
cat > suites/email-triage/variant.haiku.yaml <<'EOF'
prompt: prompts/classifier_v1.yaml
provider: anthropic
model: claude-haiku-5-5
price:
  input_usd_per_mtok: 0.10
  output_usd_per_mtok: 0.50
EOF
export LLM__ANTHROPIC_API_KEY=<your key>                 # or put it in .env, which git ignores
uv run regression-detector gate email-triage --variant suites/email-triage/variant.haiku.yaml
```

- The prompt path is relative to the Variant file. An Anthropic Variant takes no `parameters`, because the Messages
  API rejects sampling parameters such as temperature.
- The price is Claude Haiku 5.5's standard API price, in USD per million tokens, for prompts up to 100K tokens. It
  only feeds the Estimated cost.
- The Judge stays on Ollama, as `suite.yaml` declares, so `llama3.2:3b` is still needed. Changing the Judge would
  change the Suite version.
- The Run is of another Variant than the Baseline's, so the gate compares the two and exits 3, Promotion required,
  unless the Run is critical. `promote` refuses it, because only a Run of the Variant in `variant.yaml` becomes the
  Baseline. To ship Haiku, change `variant.yaml` itself in a pull request.
- A hosted model isn't deterministic: a Suite gating one should run each case 3 times (`repeats: 3` in `suite.yaml`).

### With Docker

The image holds the CLI and its migrations, and runs as a non-root user (uid 1000). It holds no Suite, model or
secret: you mount the Suites, and the container reaches the Ollama on your machine. Each release publishes it to GHCR
for linux/amd64 and linux/arm64. From a clone of the repo, which has the Suites:

```bash
docker pull ghcr.io/calorenzo21/llm-regression-detector:1.0.0
mkdir -p reports
docker run --rm -e LLM__OLLAMA_HOST=http://host.docker.internal:11434 \
  -v "$PWD/suites:/app/suites:ro" -v "$PWD/reports:/app/reports" \
  ghcr.io/calorenzo21/llm-regression-detector:1.0.0 gate email-triage --no-history
```

To run the code you have checked out instead, build the image with `docker build -t regression-detector .` and run
`regression-detector` in place of the GHCR image.

- On Linux, add `--add-host=host.docker.internal:host-gateway`, and with a uid other than 1000,
  `--user "$(id -u):$(id -g)"`.
- With Colima, run it from a directory under your home: Colima shares only your home with its VM by default, and a
  mount from anywhere else arrives empty.
- For a Variant or a Judge on Anthropic, add `-e LLM__ANTHROPIC_API_KEY`, which without a value passes the shell's key.

`compose.yaml` builds the image from your checkout and runs it with Postgres for Run history. Every
`docker compose run` of the detector starts Postgres, waits for it and applies `db upgrade` before the command:

```bash
docker compose run --rm detector gate email-triage       # the Run goes to Postgres
docker compose run --rm detector history
docker compose down                                      # keeps Run history; `down -v` deletes it
```

## The Suite format

A Suite is a directory under `suites/`:

```text
suites/email-triage/
├── suite.yaml              what the Suite measures: categories, Scorers, thresholds, repeats, promotion_drift
├── golden_dataset.jsonl    the Golden dataset: one labeled case per line
├── variant.yaml            the Variant main ships: prompt file, provider, model, parameters, price
├── prompts/
│   └── classifier_v1.yaml  the system prompt and its few-shot examples
└── baseline.json           the Baseline: only `promote` writes it
```

**The Golden dataset** has 40 hand-labeled cases: technical 12, account 12, billing 11 and general 5. A person decided
each expected category. An LLM can draft the emails, but a borderline email has no objective category, only the one
the product's routing needs. The emails and summaries were translated from the Spanish originals by Claude without
human review, with every label unchanged; `scripts/compare_golden_labels.py` checks that a rewrite keeps each case's
id, category and difficulty.

```json
{"id": "billing-001", "email": "Hello, good afternoon,\n\nLast month I cancelled my Pro plan subscription on the 3rd, but that very same day I was hit with the annual charge of €249.00. ...", "expected_category": "billing", "expected_summary": "The customer requests a full refund of the €249 annual Pro plan charge for having cancelled within the 14-day guarantee period.", "expected_difficulty": "easy", "notes": "Clear refund case with concrete details (invoice, amount, card). It mentions a cancellation, which could tempt a classification as 'account', but the core intent and the requested action are the refund, so it belongs to billing. ..."}
```

`expected_difficulty` (easy, medium or hard) is recorded with each case's result, in the Baseline and in Run
history, and `notes` records why the case exists.

**`suite.yaml`** declares the categories, the Scorers, the thresholds, the repeats and the Promotion drift policy:

```yaml
name: email-triage
repeats: 1
categories: [billing, technical, account, general]
scorers:
  category: exact-match            # the predicted category must equal the expected one
  judge:                           # grades each summary from 1 to 5
    provider: ollama               # without provider and model: anthropic, claude-sonnet-5-5
    model: llama3.2:3b             # another family than the Variant's, so it doesn't favor its own wording
    rubric: |
      You are a strict grader of customer support email summaries. ...
thresholds:
  warning: 3
  critical: 8
  category_collapse: 25
  judge_mean_warning: 0.3
  judge_mean_critical: 0.6
promotion_drift:
  window: 7                        # the latest 7 Baselines, the current one included
  threshold: 8                     # a fall of more than 8 points across them is Promotion drift
```

**`variant.yaml`** declares the Variant:

```yaml
prompt: prompts/classifier_v1.yaml   # relative to this file
provider: ollama                     # or anthropic, which needs LLM__ANTHROPIC_API_KEY
model: qwen2.5:7b
parameters:
  temperature: 0
price:                               # USD per million tokens; Ollama charges nothing
  input_usd_per_mtok: 0
  output_usd_per_mtok: 0
```

**What a change does.** The Suite version and the Variant fingerprint are content hashes. A version number in a file
can be forgotten, and a hash can't:

| You change | It changes | The gate |
|---|---|---|
| the Golden dataset, or the Scorers, the Judge's rubric, provider or model included | the Suite version | exits 3: the Baseline isn't comparable until a Run of the new Suite version is promoted |
| the prompt's content, the provider, the model or the parameters | the Variant fingerprint | compares, then exits 3 until the Run is promoted, unless it is critical |
| the thresholds, the repeats or `promotion_drift` | nothing | gates against the same Baseline |
| the price, the prompt file's name or its declared `version` | nothing | gates against the same Baseline |

The order of the lines in the Golden dataset changes nothing either: the Suite version hashes the cases sorted by id.

**`baseline.json`** records the Suite version, the Variant and its fingerprint, each case's result (its Votes, the
majority category, whether it passed and was flaky, and its Judge score), accuracy overall and by category with case
counts, the Judge mean, the Footprint, the commit the Run ran on and when. The file carries its schema version: a
Baseline of another schema isn't compared, and `gate` exits 3 until a Run is promoted again.

To add a Suite, create its directory with these files and gate it with `gate <name>`. `nightly-drift.yml` checks every
Suite under `suites/`; `eval.yml` and `promote-baseline.yml` name `email-triage` in their `SUITE` variable.

## Changing the Baseline: Promotion

The Baseline changes only through Promotion, the explicit act of making a Candidate run the new Baseline, and only
`promote` writes `baseline.json` ([ADR-0002](docs/adr/0002-baselines-live-in-the-repo.md)). `promote` refuses:

- an **Incomplete run**, which a provider failure stopped before every case was scored;
- a **Stale run**, of a Suite version that is no longer the current one;
- a Run of another Variant than `variant.yaml`'s, such as one from `gate --variant`, so the Baseline always describes
  the Variant main ships;
- a critical Run: Promotion never bypasses the gate.

**By label, in a pull request.** Gate the branch, then add the `promote-baseline` label. CI promotes the Candidate run
the gate recorded for the PR's head commit and commits `baseline.json` to the PR branch, authored by whoever added the
label. See [Promotion by label](#promotion-by-label-promote-baselineyml).

**By hand.** Promote the Run file a gate wrote, and commit `baseline.json` in the same pull request as the Variant
change:

```bash
uv run regression-detector gate email-triage
uv run regression-detector promote email-triage --run reports/email-triage.json
```

Prefer a Baseline from a CI Run, as the label promotes, so that a pull request's gate compares Runs made on the same
hardware: a local Run can predict differently, and its latencies are far lower. To promote a CI Run by hand, download
its `eval-report` artifact:

```bash
gh run download <run-id> -n eval-report -D /tmp/eval-report
uv run regression-detector promote email-triage --run /tmp/eval-report/email-triage.json
```

## CI workflows

| Workflow | Runs | What it does |
|---|---|---|
| [`ci.yml`](.github/workflows/ci.yml) | on every pull request | lint, tests, a secret scan and the Docker image |
| [`eval.yml`](.github/workflows/eval.yml) | on every pull request, and on demand | the regression gate, with a sticky PR comment |
| [`promote-baseline.yml`](.github/workflows/promote-baseline.yml) | when a PR gets the `promote-baseline` label | Promotion by label |
| [`nightly-drift.yml`](.github/workflows/nightly-drift.yml) | every night at 03:37 UTC, and on demand | Provider drift and Promotion drift on main |
| [`release.yml`](.github/workflows/release.yml) | on a `vX.Y.Z` tag, and on demand as a rehearsal | the image on GHCR and the GitHub Release |

CI runs every model on Ollama on the runner's CPU, so it needs no API key.

### Main's ruleset

`main` is protected by a ruleset, kept in [`.github/rulesets/protect-main.json`](.github/rulesets/protect-main.json):

- **Only through a pull request.** A direct push to `main` is rejected, and so are force pushes and deleting it.
- **Five checks.** A pull request merges once `lint`, `tests`, `secrets`, `image` and `eval` pass, each run by GitHub
  Actions. It needn't be up to date with `main`, or every merge would send the other open pull requests that change
  `GATED_PATHS` through another Run.
- **No approvals, no bypass.** The maintainer merges their own pull requests, and no one can skip the checks, the
  maintainer included.

Editing the file changes nothing by itself. Apply it with
`gh api -X PUT repos/{owner}/{repo}/rulesets/<id> --input .github/rulesets/protect-main.json`, where
`gh api repos/{owner}/{repo}/rulesets` lists the id.

### Lint, tests, secrets and image (`ci.yml`)

Runs `make lint` (ruff, and the import-linter contracts below), `make typecheck` (mypy strict) and `make test` (the
three test levels with the coverage floor, Postgres included). [gitleaks](https://github.com/gitleaks/gitleaks) scans
the pull request's commits for secrets. A fourth job builds the image, checks that it runs as a non-root user, holds no
Suite and carries the licence, and runs `history` through compose against Postgres.

### The gate (`eval.yml`)

The gate runs on every pull request, whatever paths it touches, so its `eval` check always reports. A pull request
that changes a Suite, a prompt, the LLM code, a dependency, the workflow itself or the action that sets Ollama up
(`.github/actions/ollama`) waits 14-35 minutes for the job: Ollama's setup, then a Run on the runner's CPU. Any other
passes in seconds. The gate also runs on demand, with `workflow_dispatch`: start it on a branch, and it comments its
report on that branch's open pull request:

```bash
gh workflow run eval-regression-gate --ref <branch>
```

- **Path filter.** The job diffs the branch with its base, `main` for a manual run. When none of those paths changed
  (`GATED_PATHS`), it passes with "No evaluation needed". A fork's pull request gets no secrets, so it skips with a
  notice. The `pull_request` trigger has no `paths` filter because a required check that never reports would leave a
  pull request pending forever, so the filter runs inside the job.
- **The Run.** It pulls the Ollama models that `variant.yaml` and `suite.yaml` name, and runs
  `gate email-triage --no-history --verbose`: the runner keeps no state, so the Run goes to no Run history.
- **The report.** The Markdown report goes to one sticky PR comment, which every run updates, and to the job's step
  summary: the Gate status and its Signals, accuracy by category with case counts, Regressions, Improvements, Flaky
  cases, the Judge mean and the Footprint. When the branch changes `baseline.json`, the comment adds the trend of the
  Baselines, the new one included. The reports are uploaded as the `eval-report` artifact, even when the gate fails.
- **The result.** The job follows `gate`'s exit code: 0 passes, and 1 (blocked), 2 (usage error),
  3 ("Promotion required: add the `promote-baseline` label") and 4 (infrastructure error) fail it.

### Promotion by label (`promote-baseline.yml`)

The `promote-baseline` label on a pull request makes its latest Candidate run the Baseline:

- **The Run** is the one the gate recorded for the PR's head commit, in its `eval-report` artifact. If a gate run of
  that commit is in progress, the job waits for it; if the commit has none, the job runs the gate itself.
- **The decision** is `promote`'s, against the head's Suite and Variant. A refused Run fails the job, and one sticky
  PR comment says why.
- **The commit** holds only `baseline.json`. The person who added the label authors it, so git records who approved
  the Baseline, and a GitHub App commits and pushes it. A push with `GITHUB_TOKEN` triggers no workflow, while the
  App's does, so `ci.yml` runs on the new head like on any push
  ([ADR-0005](docs/adr/0005-push-the-promotion-commit-with-a-github-app.md)). If the branch moved since the label was
  added, the push is rejected: add the label again.
- **The label** is removed when the job ends, whatever the outcome, so it can be added again after more pushes.
- **Forks** aren't supported: their token is read-only and they get no secrets, so the job fails and says so.

Set the App up once:

1. Create it at <https://github.com/settings/apps/new>: any free name, the repo's URL as its Homepage URL,
   **Webhook > Active** unchecked and, under *Repository permissions*, **Contents: Read and write**. Make it
   installable only on your account.
2. Note its **App ID**, generate a private key (a `.pem` file downloads) and install the App on this repo only
   (*Install App > Only select repositories*).
3. Store the ID as a variable and the key as a secret, then delete the `.pem`:

   ```bash
   gh variable set PROMOTE_APP_ID --body <App ID>
   gh secret set PROMOTE_APP_PRIVATE_KEY < <file>.pem
   ```

4. Create the label:

   ```bash
   gh label create promote-baseline --color 0e8a16 --description "Promote this PR's Candidate run to the Baseline"
   ```

### Nightly drift (`nightly-drift.yml`)

Every night at 03:37 UTC, and on demand with `gh workflow run nightly-drift --ref main`, the job checks every Suite on
main:

- **Provider drift.** `drift provider <suite> --no-history` runs again the Variant that `baseline.json` records, and
  gates that Run against the Baseline. Nothing in the repo changed, so a Gate status other than ok means the provider
  changed the model behind the same name.
- **Promotion drift.** Every Promotion passes the gate, but a series of Promotions that each lose 2.5 points would pass
  every one. `drift promotion <suite>` reads the Suite's Baselines from the git history of `baseline.json`, along the
  first parents (on main, one per merged Promotion), and flags a fall in accuracy of more than `promotion_drift`'s
  `threshold` from the oldest to the newest of the last `window` Baselines
  ([ADR-0006](docs/adr/0006-promotion-drift-is-a-fall-across-the-baselines-git-recorded.md)). The trend restarts when
  the Suite version changes, and needs at least two Baselines. It reads the whole history, so the checkout fetches
  all of it; in a shallow clone the command exits 2.

On drift, each command posts an alert to Slack (the `SLACK_WEBHOOK_URL` secret; without it, the alert goes to the job's
log), and the workflow opens an issue labeled `drift`, or comments on the one already open. The job fails only when a
check couldn't finish.

| Repo setting | Kind | Needed by |
|---|---|---|
| `PROMOTE_APP_ID` | variable | `promote-baseline.yml` |
| `PROMOTE_APP_PRIVATE_KEY` | secret | `promote-baseline.yml` |
| `SLACK_WEBHOOK_URL` | secret, optional | `nightly-drift.yml` |

### Releases (`release.yml`)

A release is a `vX.Y.Z` tag on a commit of `main` whose `pyproject.toml` has that version and whose
[CHANGELOG](CHANGELOG.md) has a section for it. The workflow checks all three, builds the image for linux/amd64 and
linux/arm64 and checks it as `ci.yml` does, pushes it to GHCR tagged with the version and `latest`, and creates the
GitHub Release with that CHANGELOG section as its notes. `gh workflow run release.yml --ref main` rehearses it and
publishes nothing.

## Architecture

The detector is a layered Python package with no web service: its only consumer is a CI job
([ADR-0001](docs/adr/0001-layered-architecture-for-a-cli-gate.md)). Arrows point from a layer to what it imports:

```mermaid
flowchart TB
    cli["<b>cli/</b><br/>Typer commands: parse, call one use case,<br/>pick the exit code"]
    composition["<b>composition.py</b><br/>the composition root:<br/>turns settings into<br/>clients and use cases"]
    services["<b>services/</b><br/>use cases: gate, promote,<br/>drift, Run history"]
    reporting["<b>reporting/</b><br/>Markdown, HTML and JSON reports,<br/>drift alerts"]
    clients["<b>clients/</b><br/>LLM: Anthropic, Ollama<br/>notifiers: Slack, console"]
    repositories["<b>repositories/</b><br/>Suite files, Baseline file,<br/>git history, Run history"]
    domain["<b>domain/</b><br/>the gate's rules:<br/>no I/O, no project imports"]
    db["<b>db/</b><br/>engine, ORM tables,<br/>Alembic migrations"]

    cli --> composition
    cli --> services
    composition --> services
    composition --> clients
    composition --> repositories
    composition --> domain
    services --> reporting
    services --> clients
    services --> repositories
    services --> domain
    reporting --> domain
    clients --> domain
    repositories --> domain
    repositories --> db
```

Two modules sit in the bottom row beside `domain/` and `db/` and are left out of the drawing: `config.py`, the typed
settings that `cli/` and the composition root read and hand down as arguments, and `exceptions.py`, the single root of
the project's errors. `make lint` and CI enforce these [import-linter](https://import-linter.readthedocs.io)
contracts, from `[tool.importlinter]` in `pyproject.toml`:

- **Layers import downwards only**: `cli` → `composition` → `services` → `reporting | clients | repositories` →
  `domain | config | exceptions | db`, and the modules in one row don't import each other.
- **The domain does no I/O and imports nothing else from the project**: no `os`, `pathlib`, `logging`, `httpx`,
  `sqlalchemy` or `subprocess`, among others. The gate's rules are tested without mocks or network.
- **The CLI reaches the rest only through services, the composition root, settings and exceptions.**
- **Settings reach services, repositories and reporting through arguments, not imports.**
- **Reporting renders from the domain alone.**
- **Only repositories reach the database.**

A new LLM provider or notifier is a module in `clients/` and a factory in `composition.py`. Every client takes its
HTTP transport from the composition root, which is the seam the end-to-end tests use.

**Run history** stores every Run, the Incomplete ones marked, to inspect trends; it never decides a gate. It is a
SQLite file by default, `results/eval.db`, and Postgres by changing only `DB__URL`. Alembic migrations evolve its
schema: `gate`, `drift provider` and `history` refuse a database that isn't migrated and name `db upgrade`, and
`--no-history` keeps `gate` and `drift provider` away from it.

## Configuration

Settings come from the environment and from a `.env` file in the directory the CLI runs in. Copy
[`.env.example`](.env.example), which explains each variable, to `.env`; git ignores it. An exported variable wins over
`.env`, and an empty one takes its default. The models aren't settings: a Suite's files declare them.

| Variable | Default | What it sets |
|---|---|---|
| `LLM__OLLAMA_HOST` | `http://127.0.0.1:11434` | where Ollama listens; from a container, `http://host.docker.internal:11434` |
| `LLM__ANTHROPIC_API_KEY` | none | the Anthropic API key, needed only by a Variant or a Judge on `anthropic` |
| `LLM__TIMEOUT_SECONDS` | `120` | how long one of the Variant's calls may take before it is retried |
| `LLM__CONCURRENCY` | `8` | the most Variant calls in flight, counting every repeat |
| `LLM__MAX_RETRIES` | `3` | retries of a call that failed for a reason that may pass |
| `LLM__RETRY_BASE_DELAY_SECONDS`, `LLM__RETRY_MAX_DELAY_SECONDS` | `1`, `60` | the backoff's first wait and its cap |
| `JUDGE__TIMEOUT_SECONDS`, `JUDGE__CONCURRENCY` | `120`, `8` | the same, for the Judge's calls |
| `DB__URL` | `sqlite:///results/eval.db` | Run history: a SQLite URL, or `postgresql+psycopg://user:password@host:5432/database` |
| `SLACK__WEBHOOK_URL` | none | where drift alerts go; without it, to the console |

`--db PATH` points one command at another SQLite file.

## Development

```bash
make setup      # uv sync, and the git hooks in .githooks
make lint       # ruff check, ruff format --check, and the import-linter contracts
make typecheck  # mypy strict
make test       # the three test levels, failing below 85% coverage
make format     # fix what ruff can, and reformat
```

The hooks run ruff on every commit, and reject a commit message with Claude or Anthropic attribution.

The tests run at three levels. Their only fake is an HTTP transport that speaks Ollama's chat API, Anthropic's
Messages API and the Slack webhook, and fails the test on any request it wasn't scripted for:

- `tests/e2e/`: the CLI end to end through Typer, with every exit code, the reports, `--format json`, retries and
  provider failures, against Suite files in a temporary directory and a temporary SQLite database.
- `tests/unit/`: the domain, with no fakes and no I/O.
- `tests/integration/`: the repositories and migrations on SQLite, and on Postgres through
  [testcontainers](https://testcontainers.com). Without Docker the Postgres tests are skipped locally; in CI they fail
  instead. With Colima, `export TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE=/var/run/docker.sock` first.

`.env.test` leaves every secret empty, so no test can call a paid API or post to Slack.

## Design decisions

- [ADR-0001](docs/adr/0001-layered-architecture-for-a-cli-gate.md): a layered architecture for a CLI-only gate.
- [ADR-0002](docs/adr/0002-baselines-live-in-the-repo.md): Baselines live in the repo and change only through a
  labeled PR.
- [ADR-0003](docs/adr/0003-repeat-cases-and-tolerate-flaky-regressions.md): every case repeats, and Flaky regressions
  only warn.
- [ADR-0004](docs/adr/0004-block-even-when-overall-accuracy-rises.md): a Candidate run can be blocked even when overall
  accuracy rises.
- [ADR-0005](docs/adr/0005-push-the-promotion-commit-with-a-github-app.md): the promotion commit is pushed with a
  GitHub App's token.
- [ADR-0006](docs/adr/0006-promotion-drift-is-a-fall-across-the-baselines-git-recorded.md): Promotion drift is a fall
  across the Baselines git recorded.

[GLOSSARY.md](GLOSSARY.md) defines the domain's terms, and [CHANGELOG.md](CHANGELOG.md) records the changes.

## License

MIT. See [LICENSE](LICENSE).
