"""An answer that doesn't parse, or names a category outside the Suite, is an invalid vote: it votes against its case,
the Run goes on, and the reports list it."""

import json
import re

import pytest

from regression_detector.domain.models import Category

from .conftest import LENIENT_THRESHOLDS, SUITE_YAML, classify

UNPARSABLE = {
    "malformed JSON": '{"category": "billing", "summ',
    "a category outside the schema": '{"category": "refunds", "summary": "Wants money back."}',
}


@pytest.fixture
def lenient(email_triage):
    """email-triage with thresholds lenient enough that the one case its invalid votes fail only warns."""
    (email_triage.directory / "suite.yaml").write_text(SUITE_YAML + LENIENT_THRESHOLDS)
    email_triage.baseline()
    return email_triage


@pytest.mark.parametrize("answer", UNPARSABLE.values(), ids=UNPARSABLE.keys())
def test_an_answer_that_does_not_parse_is_an_invalid_vote_and_the_gate_still_decides(lenient, ollama, gate, answer):
    classify(lenient, ollama)
    ollama.answers_classification(lenient.cases[0].email, answer)

    result = gate()

    assert result.exit_code == 0
    assert "Gate status: WARNING" in result.stdout
    assert "Cases with invalid votes (1)" in result.stdout
    assert re.search(r"billing-001\s+billing\s+invalid, invalid, invalid", result.stdout)


def test_the_log_says_why_each_vote_is_invalid(lenient, ollama, gate):
    classify(lenient, ollama)
    ollama.answers_classification(lenient.cases[0].email, UNPARSABLE["a category outside the schema"])

    result = gate()

    assert (
        "WARNING: Case billing-001 voted for no category: variant-model answered outside the ClassifierOutput schema: "
        """'{"category": "refunds", "summary": "Wants money back."}'"""
    ) in result.stderr


def test_the_json_report_lists_the_cases_with_invalid_votes(lenient, ollama, gate):
    classify(lenient, ollama)
    ollama.answers_classification(lenient.cases[0].email, UNPARSABLE["malformed JSON"])

    document = json.loads(gate("--format", "json").stdout)

    assert document["invalid_votes"] == [{"case_id": "billing-001", "expected": "billing", "votes": [None, None, None]}]


def test_the_html_report_lists_the_cases_with_invalid_votes(lenient, ollama, gate, tmp_path):
    classify(lenient, ollama)
    ollama.answers_classification(lenient.cases[0].email, UNPARSABLE["malformed JSON"])

    gate()

    html = (tmp_path / "reports" / "email-triage.html").read_text()
    assert "Cases with invalid votes (1)" in html
    assert "invalid, invalid, invalid" in html


def test_an_invalid_vote_keeps_its_calls_figures_in_the_footprint(lenient, ollama, gate):
    lenient.priced((100, 500))
    classify(lenient, ollama)
    ollama.answers_classification(lenient.cases[0].email, UNPARSABLE["malformed JSON"])

    document = json.loads(gate("--format", "json").stdout)

    # Every one of the 24 calls answered with 120 input and 30 output tokens, the invalid ones too
    assert document["candidate"]["footprint"]["total_tokens"] == 3600


def test_a_category_the_suite_does_not_declare_is_an_invalid_vote(email_triage, ollama, gate):
    email_triage.declares_only([Category.BILLING, Category.TECHNICAL, Category.ACCOUNT], LENIENT_THRESHOLDS)
    email_triage.baseline()
    classify(email_triage, ollama)
    ollama.classifies(email_triage.cases[0].email, Category.GENERAL)

    result = gate()

    assert result.exit_code == 0
    assert re.search(r"billing-001\s+billing\s+invalid, invalid, invalid", result.stdout)
    assert "Case billing-001 voted for no category: variant-model answered general, which the Suite does not declare" in (
        result.stderr
    )
