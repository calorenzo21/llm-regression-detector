"""Gate a Suite: evaluate its Variant as a Candidate run, gate it against the Suite's Baseline, report it and record it."""

import json
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..clients.llm import LLMClient
from ..domain.baseline_gate import GateResult, OutdatedBaseline, gate_against_baseline
from ..domain.models import Run
from ..domain.records import RunRecord, SuiteRecord, VariantRecord
from ..domain.suite import JudgeScorer, Suite, Variant
from ..exceptions import IncompleteRunError, InfrastructureError, UsageError
from ..reporting.html import render_gate_report
from ..reporting.json_report import gate_document
from ..reporting.markdown import render_gate_markdown, render_incomplete_markdown
from ..repositories.baseline_file import BASELINE_FILE, read_baseline
from ..repositories.git import source_commit
from ..repositories.reports import remove_reports, write_report
from ..repositories.run_history import RunHistory
from ..repositories.suite_files import VARIANT_FILE, load_recorded_variant, load_suite, load_variant, suite_directory
from .evaluation import Evaluation, Judge, evaluate_variant
from .summaries import CaseProgress, GateReports, SuiteEvaluationStart, SuiteGateSummary


class SuiteGateObserver(Protocol):
    """Follows a gate while it evaluates, so its caller can show progress before the summary exists."""

    def evaluation_started(self, start: SuiteEvaluationStart) -> None: ...

    def case_evaluated(self, progress: CaseProgress) -> None: ...


@dataclass(frozen=True)
class SuiteGateRequest:
    # The Suite's name: its directory under suites/
    suite: str
    # A variant.yaml to evaluate instead of the Suite's own
    variant: Path | None = None
    # Where the HTML, JSON and Markdown reports go
    out_dir: Path = Path("reports")
    # Evaluate the Variant the Baseline records instead of a variant.yaml's, as a check for Provider drift does
    baseline_variant: bool = False


class SuiteGate:
    """Gates Candidate runs of a Suite's Variant against the Suite's Baseline file."""

    def __init__(
        self,
        llm_for: Callable[[Variant], LLMClient],
        concurrency: int,
        judge_for: Callable[[JudgeScorer], LLMClient],
        judge_concurrency: int,
    ) -> None:
        """`llm_for` builds the client of a Variant's provider, model and parameters, and `judge_for` the client of a
        Judge's provider and model. A Run has at most `concurrency` of its Variant's calls in flight, and at most
        `judge_concurrency` of its Judge's."""
        self._llm_for = llm_for
        self._concurrency = concurrency
        self._judge_for = judge_for
        self._judge_concurrency = judge_concurrency

    async def run(self, request: SuiteGateRequest, history: RunHistory | None, observer: SuiteGateObserver) -> SuiteGateSummary:
        """Evaluate, gate, write the reports, and store the Candidate run in `history` unless it is None.

        Every file is read, and Run history checked, before the first LLM call,
        so a usage error or an unmigrated database costs nothing.

        Raises IncompleteRunError when a provider failure stops the Run, once
        its JSON report and `history` keep what it scored as an Incomplete run.
        """
        directory = suite_directory(request.suite)
        suite = load_suite(directory)
        stored_baseline = read_baseline(directory / BASELINE_FILE)
        if request.baseline_variant:
            variant = _baseline_variant(directory, suite, stored_baseline)
        else:
            variant = load_variant(request.variant or directory / VARIANT_FILE)
        if history is not None:
            history.check_migrated()
        # A gate that stops before it decides must leave no report of an earlier one, which would claim its Gate status
        remove_reports(*_report_paths(request.out_dir, suite).values())

        evaluation = await self._evaluate(suite, variant, directory, observer)
        candidate_run = evaluation.run
        candidate = RunRecord.of_run(candidate_run, suite, variant)
        if evaluation.stopped_by is not None:
            raise _keep_incomplete(request.out_dir, suite, candidate_run, candidate, history, evaluation.stopped_by)
        result = gate_against_baseline(stored_baseline, candidate, suite.categories, suite.thresholds)
        # An outdated Baseline is reported as none: nothing in it can be read
        baseline = stored_baseline if isinstance(stored_baseline, RunRecord) else None

        reports = _write_reports(request.out_dir, suite, candidate_run, candidate, baseline, result)
        if history is not None:
            history.save(candidate_run)
        return SuiteGateSummary(
            candidate=candidate,
            baseline=baseline,
            baseline_file=directory / BASELINE_FILE,
            result=result,
            reports=reports,
            saved=history is not None,
        )

    async def _evaluate(self, suite: Suite, variant: Variant, directory: Path, observer: SuiteGateObserver) -> Evaluation:
        """The Candidate run, with what it measured and evaluated, the Price it was estimated at, and the commit it ran on,
        and the failure that stopped it, if one did."""
        observer.evaluation_started(
            SuiteEvaluationStart(
                SuiteRecord.of(suite),
                VariantRecord.of(variant),
                case_count=len(suite.golden_dataset.cases),
                repeats=suite.repeats,
                judge=suite.scorers.judge,
            )
        )
        # Both clients exist before the first call, so a Judge that can't run costs no call of the Variant's
        async with AsyncExitStack() as clients:
            llm = await clients.enter_async_context(self._llm_for(variant))
            judge = None
            if suite.scorers.judge is not None:
                judge_llm = await clients.enter_async_context(self._judge_for(suite.scorers.judge))
                judge = Judge(judge_llm, rubric=suite.scorers.judge.rubric, concurrency=self._judge_concurrency)
            evaluation = await evaluate_variant(
                variant.prompt,
                suite.golden_dataset,
                llm,
                categories=suite.categories,
                repeats=suite.repeats,
                concurrency=self._concurrency,
                judge=judge,
                on_case=observer.case_evaluated,
            )
        run = evaluation.run.model_copy(
            update={
                "suite": suite.name,
                "suite_version": suite.version,
                "variant_fingerprint": variant.fingerprint,
                "provider": variant.provider,
                "price": variant.price,
                "source_commit": source_commit(directory),
            }
        )
        return Evaluation(run=run, stopped_by=evaluation.stopped_by)


def _baseline_variant(directory: Path, suite: Suite, baseline: RunRecord | OutdatedBaseline | None) -> Variant:
    """The Variant `baseline` records, to run again as it ran. Raises UsageError when there is none to run, or a Run of
    it could not be compared with the Baseline."""
    path = directory / BASELINE_FILE
    if baseline is None:
        raise UsageError(
            f"Suite {suite.name} has no Baseline ({path}), so there is no Variant to run again: promote a Run first."
        )
    if isinstance(baseline, OutdatedBaseline):
        raise UsageError(
            f"{path} has a schema this version of the gate doesn't read, so its Variant can't be run again: promote a Run first."
        )
    if baseline.suite.version != suite.version:
        raise UsageError(
            f"The Baseline is not comparable: the Suite version changed since the Baseline ({baseline.suite.version[:12]} → "
            f"{suite.version[:12]}), so its Golden dataset or Scorers differ. Promote a Run of the current Suite first."
        )
    return load_recorded_variant(directory, baseline.variant)


def _report_paths(out_dir: Path, suite: Suite) -> dict[str, Path]:
    """Where a gate of `suite` writes its JSON, HTML and Markdown reports."""
    return {
        "json": out_dir / f"{suite.name}.json",
        "html": out_dir / f"{suite.name}.html",
        "markdown": out_dir / f"{suite.name}.md",
    }


def _keep_incomplete(
    out_dir: Path,
    suite: Suite,
    candidate_run: Run,
    candidate: RunRecord,
    history: RunHistory | None,
    stopped_by: InfrastructureError,
) -> IncompleteRunError:
    """Keep an Incomplete run in its JSON report, which claims no Gate status, and in `history` unless it is None,
    explain it in the Markdown report, and return the error that says so.

    A Run that scored no case keeps nothing: it has no result to keep.
    """
    scored = f"The Run stopped with {len(candidate.cases)} of {len(suite.golden_dataset.cases)} cases scored"
    if not candidate.cases:
        return IncompleteRunError(f"{stopped_by}. {scored}, so there is no gate decision. Nothing was kept.")
    paths = _report_paths(out_dir, suite)
    document = gate_document(candidate, None, GateResult())
    json_path = write_report(paths["json"], json.dumps(document, indent=2, ensure_ascii=False) + "\n")
    write_report(paths["markdown"], render_incomplete_markdown(candidate, len(suite.golden_dataset.cases), str(stopped_by)))
    kept = f"{json_path} keeps it"
    if history is not None:
        history.save(candidate_run)
        kept = f"{json_path} and Run history keep it"
    return IncompleteRunError(f"{stopped_by}. {scored}, so there is no gate decision. {kept} as an incomplete Run.")


def _write_reports(
    out_dir: Path,
    suite: Suite,
    candidate_run: Run,
    candidate: RunRecord,
    baseline: RunRecord | None,
    result: GateResult,
) -> GateReports:
    """The JSON and Markdown reports, always, and the HTML report when there is a Baseline to compare with."""
    paths = _report_paths(out_dir, suite)
    document = gate_document(candidate, baseline, result)
    json_path = write_report(paths["json"], json.dumps(document, indent=2, ensure_ascii=False) + "\n")
    markdown_path = write_report(paths["markdown"], render_gate_markdown(candidate, baseline, result))
    html_path = None
    if baseline is not None and result.comparison is not None:
        emails = {case.id: case.email for case in suite.golden_dataset.cases}
        summaries = {case.case_id: case.predicted_summary for case in candidate_run.result_cases}
        html = render_gate_report(candidate, baseline, result.comparison, emails, summaries)
        html_path = write_report(paths["html"], html)
    return GateReports(json=json_path, html=html_path, markdown=markdown_path)
