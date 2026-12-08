# A Candidate run can be blocked even when overall accuracy rises

The Gate status is decided case by case and category by category, not only by overall accuracy: any Regression makes it at least warning, and a Category collapse (one category dropping more than 25 points) makes it critical even when overall accuracy rises. During development, on the first version of this Suite, a prompt change raised overall accuracy by 2.5 points while the `general` category fell 40 points, with 2 Regressions hidden behind 3 Improvements. A gate on overall accuracy alone would have approved it.

## Considered Options

- **A single threshold on overall accuracy**, the obvious gate. It approves any change that is better on average, however badly it breaks one category.

## Consequences

A change that is better on average can be blocked, so the PR comment shows the per-category table and every Regression to explain why. With few cases in a category (`general` has 5), one case moves that category 20 points, which is why the collapse threshold sits above a single case.
