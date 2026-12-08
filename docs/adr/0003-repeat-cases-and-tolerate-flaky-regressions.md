# Every case runs three times and Flaky regressions only warn

Hosted LLM APIs are not deterministic even at temperature 0, so a single execution can flip a case with nothing changed, and a gate that blocks on noise ends up bypassed. Every Run, Baselines included, executes each case three times (configurable) and takes the majority result. A case whose repeats disagree is a Flaky case, and a Regression on a Flaky case can raise the Gate status to warning but never to critical.

## Considered Options

- **One execution with wider thresholds.** It throws away the per-case resolution the gate exists for: with 40 cases, one case is 2.5 points.
- **Assume determinism.** It held with local Ollama at temperature 0, where three identical Runs showed no noise, but it does not hold for the hosted models the gate now evaluates.

## Consequences

A Run costs three times the LLM calls. Flaky cases are listed in the PR comment, so instability is visible instead of averaged away.
