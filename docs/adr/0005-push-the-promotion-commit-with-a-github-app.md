# The promotion commit is pushed with a GitHub App's token

The `promote-baseline` label makes CI commit the PR's Candidate run to the PR branch as the new Baseline (ADR-0002). A push made with the workflow's `GITHUB_TOKEN` triggers no workflow, so that commit, the PR's new head, would get no lint, tests or gate, and a ruleset requiring them would hold the PR until someone pushed again. The promote job pushes with a token from a GitHub App installed on this repo alone, with Contents read and write: its push triggers `ci.yml` and the gate like any other push, so the new head's checks come from real runs. The person who added the label is the commit's author and the App its committer, so the Baseline's git history records who approved it.

## Considered Options

- **A personal access token.** It triggers the same workflows with less setup, but it is a long-lived credential of the owner's account that expires and must be rotated, and its pushes read as the owner's own.
- **The promote job setting the statuses** of the new head. No setup and no second Run: the gate's status could come from the Run just promoted, which its own Baseline can't fail. But that Run says nothing about lint, tests or the image, whose statuses would be copied from the parent commit: green required checks on a commit nothing ran on. A ruleset that pins each check to the app that runs it may not accept them either.
- **Dispatching the workflows with `GITHUB_TOKEN`**, which may trigger `workflow_dispatch`. Those runs attach to the commit but not to the PR: #60's manual gate run is on its head commit and missing from the PR's checks, so it can't satisfy a required check.

## Consequences

The owner creates the App once and stores its ID in the `PROMOTE_APP_ID` variable and its private key in the `PROMOTE_APP_PRIVATE_KEY` secret; the README's CI section has the steps. Like any secret, the key is readable by the workflows of any branch pushed to this repo, but a token it mints lasts an hour and reaches only this repo's contents.

Every promotion runs the checks again on the new head. Once the gate runs on every PR, that includes another gate job of 18-35 minutes, whose Run is gated against the Baseline just promoted from the same Variant.

The label's workflow runs on `pull_request`, so it runs the workflow of the PR's own branch and never runs a fork's code with a write token. A fork's PR gets a read-only token and no secrets, so it can't be promoted: the job fails saying so.
