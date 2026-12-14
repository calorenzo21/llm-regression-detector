"""When Promotion refuses a Candidate run: a stale Run, a Run of another Variant than the declared one, or a critical Run."""

import pytest

from regression_detector.domain.models import Category, GateStatus
from regression_detector.domain.promotion import PromotionRefusal, promotion_refusal
from regression_detector.domain.records import GatedRun, SuiteRecord, VariantRecord
from regression_detector.domain.suite import Parameters, Provider

SUITE = SuiteRecord(name="email-triage", version="suite-version")
DECLARED = VariantRecord(
    prompt_file="prompts/classifier_v1.yaml",
    provider=Provider.OLLAMA,
    model="test-model",
    parameters=Parameters(),
    fingerprint="declared-fingerprint",
)


@pytest.fixture
def gated(record_factory):
    def make(
        status: GateStatus | None, suite_version: str = "suite-version", fingerprint: str = "declared-fingerprint"
    ) -> GatedRun:
        """A Run of `suite_version` and of the Variant with `fingerprint`, that the gate gave `status`."""
        candidate = record_factory(
            {"billing-001": (Category.BILLING, Category.BILLING)}, suite_version=suite_version, fingerprint=fingerprint
        )
        return GatedRun(candidate=candidate, status=status)

    return make


@pytest.mark.parametrize("status", [GateStatus.OK, GateStatus.WARNING, None], ids=["ok", "warning", "no Baseline"])
def test_a_run_of_the_current_suite_and_the_declared_variant_that_the_gate_did_not_block_is_promoted(gated, status):
    assert promotion_refusal(gated(status), SUITE, DECLARED) is None


def test_a_critical_run_is_refused(gated):
    assert promotion_refusal(gated(GateStatus.CRITICAL), SUITE, DECLARED) is PromotionRefusal.CRITICAL


def test_a_run_of_another_variant_is_refused_as_such_even_when_critical(gated):
    other = gated(GateStatus.CRITICAL, fingerprint="experiment-fingerprint")

    assert promotion_refusal(other, SUITE, DECLARED) is PromotionRefusal.OTHER_VARIANT


def test_a_stale_run_is_refused_as_stale_even_of_another_variant(gated):
    stale = gated(GateStatus.CRITICAL, suite_version="older-suite-version", fingerprint="experiment-fingerprint")

    assert promotion_refusal(stale, SUITE, DECLARED) is PromotionRefusal.STALE
