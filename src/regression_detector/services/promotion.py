"""Promote a Candidate run: the Run a gate recorded in its JSON report becomes the Suite's Baseline."""

from pathlib import Path

from ..domain.promotion import promotion_refusal
from ..domain.records import SuiteRecord, VariantRecord
from ..exceptions import RunFileError
from ..repositories.baseline_file import BASELINE_FILE, write_baseline
from ..repositories.reports import read_run_file
from ..repositories.suite_files import VARIANT_FILE, load_suite, load_variant, suite_directory
from .summaries import PromotionSummary


def promote(suite_name: str, run_file: Path) -> PromotionSummary:
    """Write the Candidate run in `run_file` as the Baseline of the Suite called `suite_name`, unless it is refused.

    The Suite is read as it is now, with the Variant its variant.yaml
    declares. A refused Run leaves the Baseline file as it was. A Run file of
    another Suite is a usage error: it names the wrong file or the wrong Suite.
    """
    directory = suite_directory(suite_name)
    suite = SuiteRecord.of(load_suite(directory))
    variant = VariantRecord.of(load_variant(directory / VARIANT_FILE))
    gated = read_run_file(run_file)
    if gated.candidate.suite.name != suite.name:
        raise RunFileError(f"{run_file} is a Run of Suite {gated.candidate.suite.name}, not {suite.name}.")
    baseline_file = directory / BASELINE_FILE
    refusal = promotion_refusal(gated, suite, variant)
    if refusal is None:
        write_baseline(gated.candidate, baseline_file)
    return PromotionSummary(candidate=gated.candidate, suite=suite, variant=variant, baseline_file=baseline_file, refusal=refusal)
