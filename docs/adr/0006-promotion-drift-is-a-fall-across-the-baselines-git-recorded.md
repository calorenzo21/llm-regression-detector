# Promotion drift is a fall across the Baselines git recorded

Promotion drift is measured on the Baselines themselves, as the git history of each Suite's `baseline.json` records them along HEAD's first parents (ADR-0002): on main, one per merged Promotion. It is the fall in accuracy, in points, from the oldest to the newest of the latest Baselines of one Suite version, up to a window, and a fall past a threshold is drift. Each Suite declares the window and the threshold in `promotion_drift` in its `suite.yaml`, outside its Suite version. Every Promotion passed the gate, so a decline that matters is one across Baselines, and only git holds the series of what was approved and merged.

## Considered Options

- **A moving average of stored Runs' accuracy below an absolute threshold**, the first `drift` command. Run history holds every Candidate run, Variants never promoted and other machines' Runs included, so the average measured whatever ran lately; CI keeps no Run history, so it never ran there; and an absolute floor such as 85% means something else in every Suite.
- **Window and threshold in the environment** (`DRIFT_WINDOW`, `DRIFT_THRESHOLD`). One value for every Suite, changed outside review. In `suite.yaml` they are reviewed with the Suite, and a Suite of 40 cases and one of 400 can differ.
- **The fall from the window's best Baseline.** It would also catch a decline that follows a rise inside the window, which the net fall misses until the low Baseline before the rise leaves the window. The net fall is what the trend's table reads from its first row to its last, and the window moves on with every Promotion.
- **Every commit that changed the file.** A pull request promoted more than once would add Baselines main never had.
- **A full window before any check.** Every change of Suite version starts the series again, so a Suite would go months unchecked. Two Baselines make a trend; the default threshold keeps a single Promotion from being drift alone.

## Consequences

`drift promotion` needs the whole history: a shallow clone is a usage error, so the workflows check out with `fetch-depth: 0`. A change of Suite version starts the trend again, as the Baselines before it measured something else. The default threshold, 8 points, is the gate's default critical threshold, so no single Promotion that passed the gate is drift on its own; a Suite that raises its critical threshold should raise this one with it.
