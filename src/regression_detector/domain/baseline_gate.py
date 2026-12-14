"""Gating a Candidate run against its Suite's Baseline, and when that requires Promotion instead."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from .diff import diff_cases
from .gate import GateDecision, decide
from .models import Category, FootprintDelta, GateStatus, RunDiff
from .records import RunRecord
from .suite import Thresholds


class PromotionReason(StrEnum):
    """Why a Candidate run can't pass until it, or another Run, is promoted to Baseline."""

    # The Suite has no Baseline yet
    NO_BASELINE = "no_baseline"
    # The Baseline file has a schema this version of the gate doesn't read
    OUTDATED_BASELINE = "outdated_baseline"
    # The Golden dataset or the Scorers changed since the Baseline, so the Runs aren't comparable
    SUITE_CHANGED = "suite_changed"
    # The Candidate run evaluates another Variant than the Baseline's
    VARIANT_CHANGED = "variant_changed"


@dataclass(frozen=True)
class OutdatedBaseline:
    """A Baseline whose file has a schema this version of the gate doesn't read, so only a Promotion replaces it."""

    # What the file declares: another version, or None when it declares none
    schema_version: object


class BaselineComparison(BaseModel):
    """A Candidate run diffed case by case with its Baseline, the Gate status that follows, and both Footprints.

    The Footprints are reported, never gated: the decision comes from the diff alone.
    """

    model_config = ConfigDict(frozen=True)

    diff: RunDiff
    decision: GateDecision
    footprint: FootprintDelta


class GateResult(BaseModel):
    """What gating a Candidate run against its Suite's Baseline found."""

    model_config = ConfigDict(frozen=True)

    # None when there is no comparable Baseline
    comparison: BaselineComparison | None = None
    promotion_required: PromotionReason | None = None


def gate_against_baseline(
    baseline: RunRecord | OutdatedBaseline | None,
    candidate: RunRecord,
    categories: Sequence[Category],
    thresholds: Thresholds,
) -> GateResult:
    """Diff the Candidate run with the Baseline and decide its Gate status, when the two compare.

    Without a Baseline, with an outdated one, or with one of another Suite
    version, there is nothing to compare and Promotion is required. A
    Candidate run of another Variant is gated, and requires Promotion unless
    it is critical: a blocked Run is never promoted, so critical takes
    precedence.
    """
    if baseline is None:
        return GateResult(promotion_required=PromotionReason.NO_BASELINE)
    if isinstance(baseline, OutdatedBaseline):
        return GateResult(promotion_required=PromotionReason.OUTDATED_BASELINE)
    if baseline.suite.version != candidate.suite.version:
        return GateResult(promotion_required=PromotionReason.SUITE_CHANGED)

    diff = diff_cases(baseline.cases, candidate.cases, categories)
    decision = decide(diff, thresholds)
    variant_changed = baseline.variant.fingerprint != candidate.variant.fingerprint
    promotion = PromotionReason.VARIANT_CHANGED if variant_changed and decision.status is not GateStatus.CRITICAL else None
    footprint = FootprintDelta.between(baseline.footprint, candidate.footprint)
    return GateResult(
        comparison=BaselineComparison(diff=diff, decision=decision, footprint=footprint), promotion_required=promotion
    )
