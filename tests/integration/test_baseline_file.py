"""The Baseline file: a Suite's schema-versioned baseline.json, and the pre-Suite file compare-baseline reads."""

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

from regression_detector.domain.models import Category, Run
from regression_detector.exceptions import OutdatedBaselineError, SuiteFileError
from regression_detector.repositories.baseline_file import read_baseline, read_legacy_baseline, write_baseline

COMMITTED_LEGACY_BASELINE = Path(__file__).parents[2] / "baselines" / "baseline.json"
B, G = Category.BILLING, Category.GENERAL


def test_a_written_baseline_reads_back_unchanged(tmp_path, record_factory):
    record = record_factory({"b1": (B, B), "g1": (G, B)}, source_commit="0123abcd")
    path = tmp_path / "suite" / "baseline.json"

    write_baseline(record, path)

    assert read_baseline(path) == record


def test_the_baseline_file_records_the_suite_the_variant_the_scores_and_their_origin(tmp_path, record_factory):
    record = record_factory(
        {"b1": (B, B), "b2": (B, G), "g1": (G, G)}, suite_version="sv", fingerprint="fp", source_commit="c0ffee"
    )
    path = tmp_path / "baseline.json"

    write_baseline(record, path)
    document = json.loads(path.read_text())

    assert document["schema_version"] == 1
    assert document["suite"] == {"name": "email-triage", "version": "sv"}
    assert document["variant"] == {
        "prompt_file": "prompts/classifier_v1.yaml",
        "provider": "ollama",
        "model": "test-model",
        "parameters": {"temperature": 0.0},
        "fingerprint": "fp",
    }
    assert document["accuracy"] == pytest.approx(2 / 3)
    assert document["categories"] == {"billing": {"cases": 2, "accuracy": 0.5}, "general": {"cases": 1, "accuracy": 1.0}}
    assert document["cases"][1] == {
        "case_id": "b2",
        "expected_category": "billing",
        "predicted_category": "general",
        "success": False,
        "difficulty": "easy",
    }
    assert (document["source_commit"], document["created_at"]) == ("c0ffee", "2026-01-01T00:00:00Z")
    assert document["run_id"] == str(record.run_id)


def test_a_missing_file_is_no_baseline(tmp_path):
    assert read_baseline(tmp_path / "baseline.json") is None


@pytest.mark.parametrize(
    ("document", "version"),
    [({"schema_version": 99}, 99), ({"id": "a pre-Suite Run", "result_cases": []}, None)],
    ids=["another schema version", "no schema version"],
)
def test_a_baseline_of_another_schema_is_outdated(tmp_path, document, version):
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(document))

    with pytest.raises(OutdatedBaselineError) as raised:
        read_baseline(path)

    assert raised.value.schema_version == version


@pytest.mark.parametrize(
    "content",
    ["{not json", json.dumps({"schema_version": 1, "suite": {"name": "email-triage"}}), "[]"],
    ids=["invalid JSON", "missing fields", "not an object"],
)
def test_a_malformed_baseline_is_a_usage_error_naming_the_file(tmp_path, content):
    path = tmp_path / "baseline.json"
    path.write_text(content)

    with pytest.raises(SuiteFileError, match=re.escape(str(path))):
        read_baseline(path)


def test_the_committed_legacy_baseline_loads():
    baseline = read_legacy_baseline(str(COMMITTED_LEGACY_BASELINE))

    assert baseline.dataset_hash
    assert baseline.result_cases


def test_a_legacy_baseline_written_before_the_rename_loads_its_dataset_hash_from_dataset_version(tmp_path):
    run = Run(
        id=uuid.uuid4(),
        timestamp=datetime(2026, 7, 28, tzinfo=UTC),
        model="qwen2.5:7b",
        prompt_version=2,
        prompt_hash="prompt-hash",
        dataset_hash="unused",
        result_cases=[],
    )
    document = run.model_dump(mode="json")
    del document["dataset_hash"]
    document["dataset_version"] = "dataset-hash"
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(document))

    assert read_legacy_baseline(str(path)).dataset_hash == "dataset-hash"
