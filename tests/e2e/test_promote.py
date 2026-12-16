"""promote SUITE --run RUN_FILE end to end: the gate's JSON report becomes the Suite's Baseline file.

Exit codes: 0 promoted, 1 refused, 2 usage error, 4 when the Baseline can't be written.
"""

import json
import re
from pathlib import Path

import pytest

from .conftest import classify

RUN_FILE = "reports/email-triage.json"


def test_after_promotion_gating_the_same_variant_passes(email_triage, ollama, gate, run_cli):
    classify(email_triage, ollama)
    first = gate()

    promoted = run_cli("promote", "email-triage", "--run", RUN_FILE)
    second = gate()

    assert first.exit_code == 3
    assert promoted.exit_code == 0
    assert second.exit_code == 0
    assert "Gate status: OK" in second.stdout
    assert "Promotion required" not in second.stdout


def test_the_promoted_baseline_keeps_its_footprint_for_the_next_gate_to_compare(email_triage, ollama, gate, run_cli):
    email_triage.priced((100, 500))
    classify(email_triage, ollama)
    gate()

    run_cli("promote", "email-triage", "--run", RUN_FILE)
    second = gate()

    assert re.search(r"Tokens\s+3,600\s+3,600\s+\+0", second.stdout)
    assert re.search(r"Estimated cost\s+\$0\.6480\s+\$0\.6480\s+\+\$0\.0000", second.stdout)


def test_a_run_of_an_older_suite_version_is_refused(email_triage, ollama, gate, run_cli):
    classify(email_triage, ollama)
    gate()
    dataset = email_triage.directory / "golden_dataset.jsonl"
    dataset.write_text(dataset.read_text().replace("The customer writes about billing.", "The customer asks about a charge."))

    result = run_cli("promote", "email-triage", "--run", RUN_FILE)

    assert result.exit_code == 1
    assert "Promotion refused: the Run is stale" in result.stdout
    assert "the Suite version changed since it" in result.stdout
    assert not email_triage.baseline_file.exists()


def test_a_critical_run_is_refused_and_the_baseline_is_left_alone(email_triage, ollama, gate, run_cli):
    baseline = email_triage.baseline().read_text()
    classify(email_triage, ollama, as_category="general")
    assert gate().exit_code == 1

    result = run_cli("promote", "email-triage", "--run", RUN_FILE)

    assert result.exit_code == 1
    assert "Promotion refused: the gate blocked the Run (Gate status critical)" in result.stdout
    assert "suites/email-triage/baseline.json is unchanged." in result.stdout
    assert email_triage.baseline_file.read_text() == baseline


def test_a_run_of_a_variant_the_suite_does_not_declare_is_refused(email_triage, ollama, gate, run_cli):
    classify(email_triage, ollama)
    gate("--variant", str(email_triage.variant("experiment.yaml", model="model-b")))

    result = run_cli("promote", "email-triage", "--run", RUN_FILE)

    assert result.exit_code == 1
    assert "Promotion refused: the Run evaluated another Variant than the one variant.yaml declares" in result.stdout
    assert not email_triage.baseline_file.exists()


def test_a_run_file_from_before_incomplete_runs_is_promoted_as_complete(email_triage, ollama, gate, run_cli):
    classify(email_triage, ollama)
    gate()
    report = json.loads(Path(RUN_FILE).read_text())
    del report["candidate"]["complete"]
    Path(RUN_FILE).write_text(json.dumps(report))

    result = run_cli("promote", "email-triage", "--run", RUN_FILE)

    assert result.exit_code == 0


def test_a_run_file_that_does_not_exist_is_a_usage_error(email_triage, run_cli):
    result = run_cli("promote", "email-triage", "--run", "reports/nowhere.json")

    assert result.exit_code == 2
    assert "reports/nowhere.json does not exist." in result.stderr


@pytest.mark.parametrize(
    "content",
    ["{not json", json.dumps({"schema_version": 1, "run_id": "a Baseline file, not a report"})],
    ids=["not JSON", "a Baseline file"],
)
def test_a_file_the_gate_did_not_write_is_a_usage_error(email_triage, run_cli, content):
    Path("run.json").write_text(content)

    result = run_cli("promote", "email-triage", "--run", "run.json")

    assert result.exit_code == 2
    assert "run.json is not a JSON report written by gate" in result.stderr
    assert not email_triage.baseline_file.exists()


def test_a_run_of_another_suite_is_a_usage_error(email_triage, ollama, gate, run_cli):
    classify(email_triage, ollama)
    gate()
    report = json.loads(Path(RUN_FILE).read_text())
    report["candidate"]["suite"]["name"] = "ticket-routing"
    Path(RUN_FILE).write_text(json.dumps(report))

    result = run_cli("promote", "email-triage", "--run", RUN_FILE)

    assert result.exit_code == 2
    assert f"{RUN_FILE} is a Run of Suite ticket-routing, not email-triage." in result.stderr
    assert not email_triage.baseline_file.exists()


def test_an_unknown_suite_is_a_usage_error(email_triage, run_cli):
    result = run_cli("promote", "no-such-suite", "--run", RUN_FILE)

    assert result.exit_code == 2
    assert "There is no Suite in suites/no-such-suite" in result.stderr


def test_promote_without_a_run_file_is_a_usage_error(email_triage, run_cli):
    assert run_cli("promote", "email-triage").exit_code == 2


def test_promote_writes_the_gated_candidate_run_and_names_it(email_triage, ollama, gate, run_cli):
    classify(email_triage, ollama)
    gate()
    candidate = json.loads(Path(RUN_FILE).read_text())["candidate"]

    result = run_cli("promote", "email-triage", "--run", RUN_FILE)

    baseline = json.loads(email_triage.baseline_file.read_text())
    assert (baseline["schema_version"], baseline["run_id"]) == (2, candidate["run_id"])
    assert baseline["cases"] == candidate["cases"]
    assert (
        f"Promoted Run {candidate['run_id'][:8]} (accuracy 100.00%, Variant ollama variant-model "
        f"{candidate['variant']['fingerprint'][:12]}) to suites/email-triage/baseline.json." in result.stdout
    )


def test_promote_reports_as_json(email_triage, ollama, gate, run_cli):
    classify(email_triage, ollama)
    gate()
    run_id = json.loads(Path(RUN_FILE).read_text())["candidate"]["run_id"]

    promoted = json.loads(run_cli("promote", "email-triage", "--run", RUN_FILE, "--format", "json").stdout)
    classify(email_triage, ollama, as_category="general")
    gate()
    refused = run_cli("promote", "email-triage", "--run", RUN_FILE, "--format", "json")

    assert (promoted["promoted"], promoted["refusal"]) == (True, None)
    assert promoted["baseline_file"] == "suites/email-triage/baseline.json"
    assert promoted["run"]["run_id"] == run_id
    assert "cases" not in promoted["run"]
    assert refused.exit_code == 1
    assert json.loads(refused.stdout)["refusal"] == "critical"


def test_promotion_replaces_a_baseline_of_an_outdated_schema(email_triage, ollama, gate, run_cli):
    email_triage.baseline_file.write_text(json.dumps({"id": "a pre-Suite Run", "result_cases": []}))
    classify(email_triage, ollama)
    assert gate().exit_code == 3

    promoted = run_cli("promote", "email-triage", "--run", RUN_FILE)

    assert promoted.exit_code == 0
    assert gate().exit_code == 0


def test_a_baseline_that_cannot_be_written_is_an_infrastructure_error(email_triage, ollama, gate, run_cli):
    classify(email_triage, ollama)
    gate()
    email_triage.baseline_file.mkdir()  # a directory where the Baseline file should go

    result = run_cli("promote", "email-triage", "--run", RUN_FILE)

    assert result.exit_code == 4
    assert "Could not write the Baseline to suites/email-triage/baseline.json" in result.stderr
