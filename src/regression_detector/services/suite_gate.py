"""Gate a Suite: evaluate its Variant as a Candidate run, gate it against the Suite's Baseline, report it and record it."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..clients.llm import LLMClient
from ..domain.baseline_gate import GateResult, gate_against_baseline
from ..domain.models import Run
from ..domain.records import RunRecord, SuiteRecord, VariantRecord
from ..domain.suite import Suite, Variant
from ..reporting.html import render_gate_report
from ..reporting.json_report import gate_document
from ..repositories.baseline_file import BASELINE_FILE, read_baseline
from ..repositories.git import source_commit
from ..repositories.reports import write_report
from ..repositories.run_history import RunHistory
from ..repositories.suite_files import VARIANT_FILE, load_suite, load_variant, suite_directory
from .evaluation import evaluate_variant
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
    # Where the HTML and JSON reports go
    out_dir: Path = Path("reports")


class SuiteGate:
    """Gates Candidate runs of a Suite's Variant against the Suite's Baseline file."""

    def __init__(self, llm_for: Callable[[Variant], LLMClient], concurrency: int) -> None:
        """`llm_for` builds the client of a Variant's provider, model and parameters; a Run has at most
        `concurrency` of its calls in flight."""
        self._llm_for = llm_for
        self._concurrency = concurrency

    async def run(self, request: SuiteGateRequest, history: RunHistory | None, observer: SuiteGateObserver) -> SuiteGateSummary:
        """Evaluate, gate, write the reports, and store the Candidate run in `history` unless it is None.

        Every file is read, and Run history checked, before the first LLM call,
        so a usage error or an unmigrated database costs nothing.
        """
        directory = suite_directory(request.suite)
        suite = load_suite(directory)
        variant = load_variant(request.variant or directory / VARIANT_FILE)
        stored_baseline = read_baseline(directory / BASELINE_FILE)
        if history is not None:
            history.check_migrated()

        candidate_run = await self._evaluate(suite, variant, directory, observer)
        candidate = RunRecord.of_run(candidate_run, suite, variant)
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

    async def _evaluate(self, suite: Suite, variant: Variant, directory: Path, observer: SuiteGateObserver) -> Run:
        """The Candidate run, with what it measured and evaluated, the Price it was estimated at, and the commit it ran on."""
        observer.evaluation_started(
            SuiteEvaluationStart(
                SuiteRecord.of(suite),
                VariantRecord.of(variant),
                case_count=len(suite.golden_dataset.cases),
                repeats=suite.repeats,
            )
        )
        async with self._llm_for(variant) as llm:
            run = await evaluate_variant(
                variant.prompt,
                suite.golden_dataset,
                llm,
                categories=suite.categories,
                repeats=suite.repeats,
                concurrency=self._concurrency,
                on_case=observer.case_evaluated,
            )
        return run.model_copy(
            update={
                "suite": suite.name,
                "suite_version": suite.version,
                "variant_fingerprint": variant.fingerprint,
                "provider": variant.provider,
                "price": variant.price,
                "source_commit": source_commit(directory),
            }
        )


def _write_reports(
    out_dir: Path,
    suite: Suite,
    candidate_run: Run,
    candidate: RunRecord,
    baseline: RunRecord | None,
    result: GateResult,
) -> GateReports:
    """The JSON report, always, and the HTML report when there is a Baseline to compare with."""
    document = gate_document(candidate, baseline, result)
    json_path = write_report(out_dir / f"{suite.name}.json", json.dumps(document, indent=2, ensure_ascii=False) + "\n")
    html_path = None
    if baseline is not None and result.comparison is not None:
        emails = {case.id: case.email for case in suite.golden_dataset.cases}
        summaries = {case.case_id: case.predicted_summary for case in candidate_run.result_cases}
        html = render_gate_report(candidate, baseline, result.comparison, emails, summaries)
        html_path = write_report(out_dir / f"{suite.name}.html", html)
    return GateReports(json=json_path, html=html_path)
