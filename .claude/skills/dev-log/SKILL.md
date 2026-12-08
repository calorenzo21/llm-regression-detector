---
name: dev-log
description: Write the work just finished (a ticket or a whole phase) as a lesson in the project's Notion dev log.
disable-model-invocation: true
---

# Dev Log

Turn what was just built into a **lesson**: one entry in the Notion dev log, written in English, while the session that built it is still in context.

The reader is Cesar, months from now, using the log as a guide to building a model regression detection system from scratch: a CI/CD-style pipeline that evaluates an LLM feature (a support-email classifier) against a hand-verified golden dataset, diffs every run case by case against the previous one, and blocks the merge on a critical regression, even when global accuracy improves. The log teaches the **how** and the **why**, not a changelog: every entry teaches how this piece works, why it was built this way rather than another, and the concepts underneath it, deeply enough that Cesar could rebuild it from scratch. It is a portfolio project, so every entry also leaves Cesar ready to explain the piece in an interview.

**Destination**: data source `collection://43007d8f-4bc1-81d6-a018-000b328b9d94` ("Model Regression Detection — Dev Log"). Fetch it before writing to get the exact property names.

## 1. Pick the branch

The argument names it: `ticket <issue#>` or `module <Fn>`. With no argument, infer it from the session: an `/implement` run is a ticket; a `/retro` that closes a phase of `PLAN.md` is a module.

- **Ticket**: one piece of the system, taught in depth.
- **Module**: the phase as a whole, taught as architecture: how the pieces fit together and how they plug into the phases before.

Done when you hold the issue number(s), the commit SHA(s), and the phase.

## 2. Gather the facts

- The issue: `gh issue view <n> --json number,title,body,url`. A module also reads every sub-issue under its parent.
- The code: `git log` and `git show <sha>` for each commit, so the lesson explains the code that exists.
- The decisions: `GLOSSARY.md`, any ADR in `docs/adr/` touched by this work, the entries this work added to the decision log in `PLAN.md` (`D1`, `D2`, …), and the session's own reasoning (alternatives weighed, tradeoffs argued, the `/retro` findings for a module).
- The plan: the phase's section in `PLAN.md`, to say where this build follows the plan and where it departs.

Done when every section in step 3 has its material, grounded in the diff, the issue, or the session.

## 3. Write the entry

Create one page in the data source:

- **Name**: `#<issue> <issue title>` for a ticket; `Phase <N>: <phase title>` for a module.
- **Type**: `Ticket` or `Module`. **Phase**: `F<N>`. **Date**: today.
- **Issue**: the issue URL (the parent issue for a module).
- **Commit**: `https://github.com/calorenzo21/llm-regression-detector/commit/<sha>`, using the last commit of the work.

Body sections, in order:

- **What was built**: the behaviour that now exists and where it lives (modules, CLI commands, CI jobs, files on disk). A module entry links each ticket entry of that phase.
- **How it works**: walk the flow end to end: what enters, which component handles it, what comes out. Draw a Mermaid diagram whenever data moves between components. Quote the few short code excerpts that carry the idea, each followed by what it does.
- **Why this way**: every design decision in the work, each as: the choice, the alternatives, the tradeoff, and why this one won here. Mark where this build departs from `PLAN.md` and why. Link the ADR when one exists.
- **Concepts**: each concept this work introduced (e.g. golden dataset, case-by-case churn, LLM-as-judge, moving-average drift, exit-code merge gate), taught from first principles: the problem it solves, how it works, and where it shows up in this code. Write it so Cesar could explain it back to someone else.
- **Problems and fixes**: each problem hit, as cause → fix → the lesson it leaves. Write `No problems.` when the session had none.

A module entry adds a last section:

- **Build order**: the sequence the phase was built in, and why that order: what each step unlocked for the next.

Done when every design decision in the diff has its why, every new concept is taught, and all properties are set. Reply with the entry's link.
