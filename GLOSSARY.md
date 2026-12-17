# Regression Detection

Gates every prompt or model change to an LLM feature by scoring it against a golden dataset and comparing the result with the last approved run.

## Suites and scoring

**Suite**:
A feature under test, packaged as its **Golden dataset**, its **Scorers**, how many times a **Run** repeats each case, and its gate thresholds. The **Variant** is not part of it: it varies per **Run**.
_Avoid_: test suite, benchmark, eval set

**Suite version**:
The identity of a **Suite**'s **Golden dataset** and **Scorers**, its **Judge**'s rubric, provider and model included. A **Baseline** is comparable only with **Candidate runs** of the same Suite version; changing a threshold, the repeats or how **Promotion drift** is measured does not change it.

**Golden dataset**:
The labeled cases a **Suite** scores every **Run** against.
_Avoid_: test set, eval dataset

**Scorer**:
A rule that grades one aspect of a case's output, such as whether the category matches or how the **Judge** rates the summary.
_Avoid_: metric, evaluator

**Judge**:
The **Scorer** in which an LLM grades a case's predicted summary against the expected one, from 1 to 5, using a rubric. Its **Suite** declares the rubric, the provider and the model, apart from the **Variant**'s.
_Avoid_: grader, evaluator

**Judge mean**:
The mean of the **Judge**'s scores in a **Run**, over the cases it scored. A case the Judge left unscored is left out of it.
_Avoid_: summary score, average score

**Variant**:
The prompt, provider, model and parameters that a **Run** evaluates.
_Avoid_: config, candidate

**Variant fingerprint**:
The identity of a **Variant**: a hash of its prompt's content, provider, model and parameters. A **Candidate run** of another fingerprint than its **Baseline**'s needs **Promotion** to pass.
_Avoid_: prompt version, prompt hash

**Price**:
What a **Variant**'s provider charges per million input tokens and per million output tokens, as its variant.yaml declares it. It is left out of the **Variant fingerprint**: it changes what the calls cost, not what the model sees.
_Avoid_: rate, pricing

## Runs and gating

**Run**:
One evaluation of a **Variant** against a **Suite**, with one result per case, which its **Votes** decide.
_Avoid_: eval, execution

**Vote**:
What one repeat of a case in a **Run** returned: a category, or none, which votes against the case. A case predicts the category most of its Votes chose; a case with no majority fails.
_Avoid_: attempt, sample, try

**Invalid vote**:
A **Vote** for no category: its answer didn't parse, named a category the **Suite** doesn't declare, or was a refusal. It counts against its case, and the **Run** goes on.
_Avoid_: failed vote, error

**Incomplete run**:
A **Run** that a provider failure stopped before every case was scored, holding the cases scored before. No **Gate status** is decided on it, and **Promotion** refuses it.
_Avoid_: partial run, failed run

**Baseline**:
The approved **Run** that every **Candidate run** is gated against. It changes only through **Promotion**.
_Avoid_: previous run, last run, reference run

**Candidate run**:
A **Run** of a proposed **Variant**, gated against the current **Baseline**.
_Avoid_: new run, current run

**Promotion**:
The explicit act of making a **Candidate run** the new **Baseline**.
_Avoid_: re-baseline, export

**Run file**:
The record a gate leaves of its **Candidate run**, with the **Gate status** it got. **Promotion** takes the new **Baseline** from it.
_Avoid_: gate report, run report

**Stale run**:
A **Candidate run** of a **Suite version** that is no longer its **Suite**'s current one. **Promotion** refuses it: it measured something the Suite no longer measures.
_Avoid_: outdated run, old run

**Regression**:
A case that passes in the **Baseline** and fails in the **Candidate run**.
_Avoid_: breakage

**Improvement**:
A case that fails in the **Baseline** and passes in the **Candidate run**.

**Churn**:
The cases that flip between the **Baseline** and the **Candidate run**: its **Regressions** plus its **Improvements**.
_Avoid_: instability

**Category collapse**:
A drop in one category's accuracy large enough to block a **Candidate run**, even when overall accuracy rises.

**Gate status**:
The outcome of comparing a **Candidate run** with its **Baseline**: ok, warning or critical. It belongs to the comparison; a **Run** alone has none.
_Avoid_: run status, severity, verdict

**Signal**:
A gate rule that a comparison triggered, with the value that triggered it: an overall accuracy drop, a **Category collapse**, a **Regression** or a drop in the **Judge mean**. The **Gate status** is the most severe status its signals raise.
_Avoid_: reason, trigger

**Flaky case**:
A case whose repeats within one **Run** disagree. Unlike **Churn**, it happens inside a single Run. A **Regression** on a Flaky case in either Run can raise the **Gate status** to warning, never to critical.
_Avoid_: unstable case, noisy case

**Run history**:
Every stored **Run**, kept to inspect trends and never used for gating.

## Footprint

**Footprint**:
What a **Run**'s calls took: their latency p50 and p95, their total tokens and their **Estimated cost**. It is reported against the **Baseline**'s and never changes the **Gate status**.
_Avoid_: usage, performance, stats

**Estimated cost**:
A **Run**'s input and output tokens priced at its **Variant**'s **Price**. Unavailable when the Variant declares no Price or a call reported no tokens.
_Avoid_: cost, spend

## Drift

**Promotion drift**:
A sustained decline across successive **Baselines**, each **Promotion** small enough to pass the gate. It is measured on the latest Baselines of one **Suite version**, as the fall in their accuracy from the oldest to the newest.

**Provider drift**:
A change in the results of an unchanged **Variant**, caused by the provider altering the model behind the same name.
_Avoid_: model drift
