"""When Promotion refuses a Candidate run: a stale Run, or one the gate blocked."""

import pytest

from regression_detector.domain.models import Category, GateStatus
from regression_detector.domain.promotion import PromotionRefusal, promotion_refusal
from regression_detector.domain.records import GatedRun, SuiteRecord

SUITE = SuiteRecord(name="email-triage", version="suite-version")


@pytest.fixture
def gated(record_factory):
    def make(status: GateStatus | None, suite_version: str = "suite-version") -> GatedRun:
        """A Run of `suite_version` that the gate gave `status`."""
        candidate = record_factory({"billing-001": (Category.BILLING, Category.BILLING)}, suite_version=suite_version)
        return GatedRun(candidate=candidate, status=status)

    return make


@pytest.mark.parametrize("status", [GateStatus.OK, GateStatus.WARNING, None], ids=["ok", "warning", "no Baseline"])
def test_a_run_of_the_current_suite_version_that_the_gate_did_not_block_is_promoted(gated, status):
    assert promotion_refusal(gated(status), SUITE) is None


def test_a_critical_run_is_refused(gated):
    assert promotion_refusal(gated(GateStatus.CRITICAL), SUITE) is PromotionRefusal.CRITICAL


def test_a_stale_run_is_refused_as_stale_even_when_critical(gated):
    stale = gated(GateStatus.CRITICAL, suite_version="older-suite-version")

    assert promotion_refusal(stale, SUITE) is PromotionRefusal.STALE
