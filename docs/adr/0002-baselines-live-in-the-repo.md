# Baselines live in the repo and change only through a labeled PR

Each Suite's Baseline is a committed file, `suites/<suite>/baseline.json`. It changes only through Promotion: the `promote-baseline` label on a pull request makes CI commit that PR's Candidate run as the new Baseline, so the Variant change and the Baseline it produces are reviewed and merged together. A pull request that changes the Variant cannot merge without Promotion, which keeps the Baseline describing the Variant on main.

## Considered Options

- **Gate against the last stored Run**, the original behaviour. That Run could come from any machine, model or dataset, so the gate's reference changed without anyone deciding it.
- **A hosted Postgres as the source of truth.** History would be shared, but every CI run would need a secret and a live database just to learn main's reference, and Promotion would leave no trace in the pull request.
- **GitHub artifacts or cache.** They expire, and nobody reviews them.
- **A separate promotion PR opened after merge.** Two pull requests per change, and a window where main's Variant and Baseline disagree.

## Consequences

CI runners keep no state. The git history of `baseline.json` records who approved each Baseline, and it is the series Promotion drift is measured on. Run history stays in a database (SQLite by default, Postgres through the URL) for trends only and never decides a gate.
