"""gate SUITE end to end: the Suite's Variant against its Baseline file, with a fake Ollama at the HTTP edge.

Exit codes: 0 ok or warning, 1 critical, 2 usage error, 3 Promotion required, 4 infrastructure error.
"""

import json
import re

import httpx2
import pytest

from regression_detector.domain.models import CallStats

from .conftest import LENIENT_THRESHOLDS, SUITE_YAML, VARIANT_MODEL, classify

# Pictographs, dingbats such as the check mark, and the selector that turns a symbol into an emoji
EMOJI = re.compile("[\U0001f000-\U0001faff☀-➿️]")


def _one_regression(email_triage, ollama):
    classify(email_triage, ollama, except_for={"billing-001": "technical"})


def _table_row(output: str, *cells: str) -> bool:
    """Whether a table has a row with `cells` in order."""
    return re.search(r"\s+".join(re.escape(cell) for cell in cells), output) is not None


# --- 0: ok or warning --------------------------------------------------------


def test_a_candidate_run_that_matches_the_baseline_passes(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama)

    result = gate()

    assert result.exit_code == 0
    assert "Gate status: OK" in result.stdout
    assert "Promotion required" not in result.stdout


def test_a_warning_passes_and_names_its_signals(email_triage, ollama, gate):
    (email_triage.directory / "suite.yaml").write_text(SUITE_YAML + LENIENT_THRESHOLDS)
    email_triage.baseline()
    _one_regression(email_triage, ollama)

    result = gate()

    assert result.exit_code == 0
    assert "Gate status: WARNING" in result.stdout
    assert "WARNING  Overall accuracy dropped 12.50 pts (warning above 3 pts)" in result.stdout
    assert "WARNING  1 Regression (warning at any)" in result.stdout


# --- 1: critical -------------------------------------------------------------


def test_a_critical_regression_blocks_and_explains_itself(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama, as_category="general")

    result = gate()

    assert result.exit_code == 1
    assert "Accuracy: 100.00% → 25.00% (-75.00 pts)" in result.stdout
    assert "CRITICAL Overall accuracy dropped 75.00 pts (critical above 8 pts)" in result.stdout
    assert "CRITICAL Category collapse in billing: dropped 100.00 pts (critical above 25 pts)" in result.stdout
    assert "WARNING  6 Regressions (warning at any)" in result.stdout
    assert "Gate status: CRITICAL" in result.stdout
    assert not EMOJI.findall(result.stdout + result.stderr)


def test_the_per_category_table_shows_each_categorys_cases(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama, as_category="general")

    result = gate()

    assert _table_row(result.stdout, "Category", "Cases", "Baseline", "Candidate", "Delta")
    assert _table_row(result.stdout, "billing", "2", "100.00%", "0.00%", "-100.00 pts")
    assert _table_row(result.stdout, "general", "2", "100.00%", "100.00%", "+0.00 pts")


def test_thresholds_come_from_suite_yaml(email_triage, ollama, gate):
    email_triage.baseline()
    _one_regression(email_triage, ollama)

    strict = gate()
    (email_triage.directory / "suite.yaml").write_text(SUITE_YAML + LENIENT_THRESHOLDS)
    _one_regression(email_triage, ollama)
    lenient = gate()

    assert (strict.exit_code, lenient.exit_code) == (1, 0)
    assert "Category collapse in billing: dropped 50.00 pts (critical above 25 pts)" in strict.stdout


def test_critical_takes_precedence_over_promotion_required(email_triage, ollama, gate):
    email_triage.baseline(variant=email_triage.variant("variant-b.yaml", model="baseline-model"))
    classify(email_triage, ollama, as_category="general")

    result = gate()

    assert result.exit_code == 1
    assert "Promotion required" not in result.stdout


# --- 2: usage error ----------------------------------------------------------


@pytest.mark.parametrize(
    ("file", "content", "message"),
    [
        ("suite.yaml", SUITE_YAML.replace("exact-match", "fuzzy"), "suite.yaml is malformed"),
        ("suite.yaml", SUITE_YAML.replace("name: email-triage", "name: triage"), "names the Suite triage"),
        ("variant.yaml", "prompt: prompts/classifier_v1.yaml\nprovider: openai\nmodel: gpt\n", "variant.yaml is malformed"),
        ("variant.yaml", "prompt: prompts/missing.yaml\nprovider: ollama\nmodel: m\n", "missing.yaml does not exist"),
        ("baseline.json", "{not json", "baseline.json is not valid JSON"),
    ],
    ids=["bad Scorer", "name of another directory", "unknown provider", "missing prompt", "unreadable Baseline"],
)
def test_a_malformed_suite_variant_or_baseline_is_a_usage_error_before_any_llm_call(email_triage, gate, file, content, message):
    # No case is scripted, so any call to the LLM fails the test
    (email_triage.directory / file).write_text(content)

    result = gate()

    assert result.exit_code == 2
    assert message in result.stderr


def test_an_unknown_suite_is_a_usage_error(run_cli, email_triage):
    result = run_cli("gate", "no-such-suite", "--no-history")

    assert result.exit_code == 2
    assert "There is no Suite in suites/no-such-suite" in result.stderr


def test_a_variant_override_that_does_not_exist_is_a_usage_error(email_triage, gate):
    result = gate("--variant", "nowhere.yaml")

    assert result.exit_code == 2
    assert "nowhere.yaml does not exist" in result.stderr


def test_a_gate_without_a_suite_is_a_usage_error(run_cli):
    assert run_cli("gate").exit_code == 2


# --- 3: Promotion required ---------------------------------------------------


def test_without_a_baseline_promotion_is_required_and_the_run_is_reported(email_triage, ollama, gate):
    classify(email_triage, ollama)

    result = gate()

    assert result.exit_code == 3
    assert "Promotion required: Suite email-triage has no Baseline yet (suites/email-triage/baseline.json)." in result.stdout
    assert _table_row(result.stdout, "billing", "2", "100.00%")
    report = json.loads((email_triage.directory.parents[1] / "reports" / "email-triage.json").read_text())
    assert report["promotion_required"] == "no_baseline"
    assert len(report["candidate"]["cases"]) == 8


def test_a_changed_golden_dataset_makes_the_baseline_not_comparable(email_triage, ollama, gate):
    email_triage.baseline()
    dataset = email_triage.directory / "golden_dataset.jsonl"
    dataset.write_text(dataset.read_text().replace("The customer writes about billing.", "The customer asks about a charge."))
    classify(email_triage, ollama, as_category="general")

    result = gate()

    assert result.exit_code == 3
    assert "Promotion required: the Baseline is not comparable: the Suite version changed since it" in result.stdout
    assert "Gate status" not in result.stdout


def test_a_changed_threshold_keeps_the_baseline_comparable(email_triage, ollama, gate):
    email_triage.baseline()
    (email_triage.directory / "suite.yaml").write_text(SUITE_YAML + LENIENT_THRESHOLDS)
    classify(email_triage, ollama)

    assert gate().exit_code == 0


def test_a_changed_variant_that_passes_requires_promotion(email_triage, ollama, gate):
    email_triage.baseline(variant=email_triage.variant("variant-b.yaml", model="baseline-model"))
    classify(email_triage, ollama)

    result = gate()

    assert result.exit_code == 3
    assert "Gate status: OK" in result.stdout
    assert "Promotion required: the Variant changed since the Baseline" in result.stdout


def test_a_baseline_of_an_outdated_schema_requires_promotion(email_triage, ollama, gate):
    email_triage.baseline_file.write_text(json.dumps({"id": "a pre-Suite Run", "result_cases": []}))
    classify(email_triage, ollama)

    result = gate()

    assert result.exit_code == 3
    assert "has a schema this version of the gate doesn't read" in result.stdout


def test_a_baseline_from_before_repeats_requires_promotion_and_is_not_compared(email_triage, ollama, gate):
    email_triage.baseline_from_before_repeats()
    classify(email_triage, ollama, as_category="general")

    result = gate()

    assert result.exit_code == 3
    assert "suites/email-triage/baseline.json has a schema this version of the gate doesn't read" in result.stdout
    assert "Gate status" not in result.stdout


# --- 4: infrastructure error -------------------------------------------------


def test_an_unreachable_provider_is_an_infrastructure_error(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama)
    ollama.fails_classification(email_triage.cases[0].email, httpx2.ConnectError("Connection refused"))

    result = gate()

    assert result.exit_code == 4
    assert "Could not reach Ollama at http://ollama.test:11434/" in result.stderr


def test_an_unmigrated_run_history_is_an_infrastructure_error_before_any_llm_call(email_triage, run_cli):
    email_triage.baseline()

    result = run_cli("gate", "email-triage")

    assert result.exit_code == 4
    assert "regression-detector db upgrade" in result.stderr


def test_a_report_that_cannot_be_written_is_an_infrastructure_error(email_triage, ollama, gate, tmp_path):
    email_triage.baseline()
    classify(email_triage, ollama)
    (tmp_path / "reports" / "email-triage.json").mkdir(parents=True)  # a directory where the JSON report should go

    result = gate()

    assert result.exit_code == 4
    assert "Could not write the report to reports/email-triage.json" in result.stderr


def test_an_unexpected_error_is_an_infrastructure_error_not_a_blocked_gate(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama)
    ollama.crashes_classification(email_triage.cases[0].email)

    result = gate(crash_expected=True)

    assert result.exit_code == 4
    assert "Unexpected error, so nothing was decided: The transport broke." in result.stderr
    assert "Traceback" in result.stderr


# --- the Variant, the reports and Run history --------------------------------


def test_the_variants_model_and_parameters_reach_the_provider(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama)

    gate()

    assert {chat["model"] for chat in ollama.chats} == {VARIANT_MODEL}
    assert {chat["options"]["temperature"] for chat in ollama.chats} == {0}


def test_a_variant_override_is_evaluated_instead_of_the_suites_own(email_triage, ollama, gate):
    email_triage.baseline()
    override = email_triage.variant("variant-b.yaml", model="model-b", temperature=0.5)
    classify(email_triage, ollama)

    result = gate("--variant", str(override))

    assert {(chat["model"], chat["options"]["temperature"]) for chat in ollama.chats} == {("model-b", 0.5)}
    assert result.exit_code == 3
    assert "the Variant changed since the Baseline" in result.stdout


def test_the_run_is_recorded_in_run_history(email_triage, ollama, gate, run_cli):
    email_triage.baseline()
    classify(email_triage, ollama)

    result = gate()
    history = json.loads(run_cli("history", "--format", "json").stdout)

    assert "Run saved to Run history." in result.stdout
    assert [run["model"] for run in history["runs"]] == [VARIANT_MODEL]


def test_no_history_gates_without_run_history(email_triage, ollama, run_cli):
    email_triage.baseline()
    classify(email_triage, ollama)

    # Run history isn't even migrated: --no-history never touches it
    result = run_cli("gate", "email-triage", "--no-history")

    assert result.exit_code == 0
    assert "Run saved" not in result.stdout


def test_the_reports_go_to_the_output_directory(email_triage, ollama, gate, tmp_path):
    email_triage.baseline()
    classify(email_triage, ollama, except_for={"billing-001": "technical"})

    result = gate("--out-dir", "out/gate")

    html = (tmp_path / "out" / "gate" / "email-triage.html").read_text()
    report = json.loads((tmp_path / "out" / "gate" / "email-triage.json").read_text())
    assert "Reports: out/gate/email-triage.html, out/gate/email-triage.json, out/gate/email-triage.md" in result.stdout
    assert "Regressions (1)</h2>" in html
    assert "Category collapse in billing" in html
    # The candidate's summary of the regressed case; the Baseline file keeps none
    assert "<td class='email'>—</td><td class='email'>A one-line summary.</td>" in html
    assert report["status"] == "critical"
    assert report["candidate"]["variant"]["model"] == VARIANT_MODEL


def test_the_gate_reports_its_decision_as_json(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama, as_category="general")

    result = gate("--format", "json", "--verbose")

    document = json.loads(result.stdout)
    assert result.exit_code == 1
    assert (document["status"], document["promotion_required"]) == ("critical", None)
    assert document["signals"][0] == {
        "signal": "overall_drop",
        "status": "critical",
        "value": 75.0,
        "threshold": 8.0,
        "category": None,
        "flaky": False,
    }
    regressions = {
        "signal": "regressions",
        "status": "warning",
        "value": 6.0,
        "threshold": None,
        "category": None,
        "flaky": False,
    }
    assert regressions in document["signals"]
    assert document["comparison"]["categories"]["billing"] == {
        "cases": 2,
        "baseline_accuracy": 1.0,
        "candidate_accuracy": 0.0,
        "delta": -1.0,
    }
    flipped = {"case_id": "billing-001", "expected": "billing", "baseline": "billing", "candidate": "general", "flaky": False}
    assert flipped in document["comparison"]["regressions"]
    assert document["candidate"]["suite"]["name"] == "email-triage"
    assert document["candidate"]["categories"]["billing"] == {"cases": 2, "accuracy": 0.0}
    assert document["baseline"]["source_commit"] == "baseline-commit"
    assert "cases" not in document["baseline"]
    assert document["reports"] == {
        "json": "reports/email-triage.json",
        "html": "reports/email-triage.html",
        "markdown": "reports/email-triage.md",
    }
    assert document["saved"] is True


def test_without_a_baseline_the_json_has_no_status_and_names_the_promotion(email_triage, ollama, gate):
    classify(email_triage, ollama)

    document = json.loads(gate("--format", "json").stdout)

    assert (document["status"], document["signals"], document["comparison"]) == (None, [], None)
    assert document["promotion_required"] == "no_baseline"
    assert document["reports"]["html"] is None


# --- the Footprint -----------------------------------------------------------

# USD per million input and output tokens. Each fake Ollama call takes 250 ms,
# 120 input and 30 output tokens, so it costs $0.027, and the 8 cases, 3 repeats each,
# take 24 calls: 3,600 tokens for $0.648.
PRICE = (100, 500)
# Each Baseline call: 200 ms, and 100 input and 20 output tokens for $0.02: 2,880 tokens for $0.48 the 24 calls
BASELINE_CALL = CallStats(latency_ms=200, input_tokens=100, output_tokens=20)


def test_the_footprint_is_reported_against_the_baselines(email_triage, ollama, gate):
    email_triage.priced(PRICE)
    email_triage.baseline(call=BASELINE_CALL)
    classify(email_triage, ollama)

    result = gate()

    assert result.exit_code == 0
    assert _table_row(result.stdout, "Footprint", "Baseline", "Candidate", "Delta")
    assert _table_row(result.stdout, "Latency p50", "200 ms", "250 ms", "+50 ms")
    assert _table_row(result.stdout, "Latency p95", "200 ms", "250 ms", "+50 ms")
    assert _table_row(result.stdout, "Tokens", "2,880", "3,600", "+720")
    assert _table_row(result.stdout, "Estimated cost", "$0.4800", "$0.6480", "+$0.1680")


def test_a_baseline_whose_calls_measured_nothing_shows_its_figures_as_unavailable_and_still_gates(
    email_triage, ollama, gate, tmp_path
):
    email_triage.baseline()
    email_triage.priced(PRICE)
    classify(email_triage, ollama)

    result = gate()

    report = json.loads((tmp_path / "reports" / "email-triage.json").read_text())
    assert result.exit_code == 0
    assert "Gate status: OK" in result.stdout
    assert _table_row(result.stdout, "Latency p50", "unavailable", "250 ms", "unavailable")
    assert _table_row(result.stdout, "Estimated cost", "unavailable", "$0.6480", "unavailable")
    assert report["comparison"]["footprint"]["total_tokens"] == {"baseline": None, "candidate": 3600, "delta": None}


def test_the_json_reports_both_footprints_and_their_deltas(email_triage, ollama, gate):
    email_triage.priced(PRICE)
    email_triage.baseline(call=BASELINE_CALL)
    classify(email_triage, ollama)

    document = json.loads(gate("--format", "json").stdout)

    assert document["candidate"]["footprint"] == {
        "latency_p50_ms": 250.0,
        "latency_p95_ms": 250.0,
        "total_tokens": 3600,
        "estimated_cost_usd": pytest.approx(0.648),
    }
    assert document["baseline"]["footprint"]["estimated_cost_usd"] == pytest.approx(0.48)
    assert document["comparison"]["footprint"]["latency_p50_ms"] == {"baseline": 200.0, "candidate": 250.0, "delta": 50.0}
    assert document["comparison"]["footprint"]["total_tokens"] == {"baseline": 2880, "candidate": 3600, "delta": 720}


def test_the_html_report_shows_the_footprint_against_the_baselines(email_triage, ollama, gate, tmp_path):
    email_triage.priced(PRICE)
    email_triage.baseline(call=BASELINE_CALL)
    classify(email_triage, ollama)

    gate()

    html = (tmp_path / "reports" / "email-triage.html").read_text()
    assert "never change the Gate status" in html
    assert (
        "<tr><td>Latency p95</td><td>200 ms</td><td>250 ms</td><td style='color:#cf222e;font-weight:600'>+50 ms</td></tr>" in html
    )
    assert "<tr><td>Tokens</td><td>2,880</td><td>3,600</td><td style='color:#cf222e;font-weight:600'>+720</td></tr>" in html
    assert (
        "<tr><td>Estimated cost</td><td>$0.4800</td><td>$0.6480</td>"
        "<td style='color:#cf222e;font-weight:600'>+$0.1680</td></tr>" in html
    )


def test_without_a_baseline_the_candidate_runs_footprint_is_reported(email_triage, ollama, gate):
    email_triage.priced(PRICE)
    classify(email_triage, ollama)

    result = gate()

    assert result.exit_code == 3
    assert _table_row(result.stdout, "Footprint", "Candidate")
    assert _table_row(result.stdout, "Latency p95", "250 ms")
    assert _table_row(result.stdout, "Tokens", "3,600")
    assert _table_row(result.stdout, "Estimated cost", "$0.6480")
