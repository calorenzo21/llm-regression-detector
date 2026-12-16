"""The Baseline file: a Suite's schema-versioned baseline.json."""

import json
import re

import pytest

from regression_detector.domain.baseline_gate import OutdatedBaseline
from regression_detector.domain.models import CallStats, Category, Price
from regression_detector.exceptions import SuiteFileError
from regression_detector.repositories.baseline_file import read_baseline, write_baseline

B, G = Category.BILLING, Category.GENERAL


def test_a_written_baseline_reads_back_unchanged(tmp_path, record_factory):
    record = record_factory({"b1": (B, (B, G, B)), "g1": (G, B)}, source_commit="0123abcd")
    path = tmp_path / "suite" / "baseline.json"

    write_baseline(record, path)

    assert read_baseline(path) == record


def test_the_baseline_file_records_the_suite_the_variant_the_scores_the_footprint_and_their_origin(tmp_path, record_factory):
    record = record_factory(
        {"b1": (B, B), "b2": (B, G), "g1": (G, G)},
        suite_version="sv",
        fingerprint="fp",
        source_commit="c0ffee",
        calls=[CallStats(latency_ms=ms, input_tokens=100, output_tokens=10) for ms in (200, 300, 400)],
        price=Price(input_usd_per_mtok=1, output_usd_per_mtok=5),
    )
    path = tmp_path / "baseline.json"

    write_baseline(record, path)
    document = json.loads(path.read_text())

    assert document["schema_version"] == 2
    assert document["suite"] == {"name": "email-triage", "version": "sv"}
    assert document["variant"] == {
        "prompt_file": "prompts/classifier_v1.yaml",
        "provider": "ollama",
        "model": "test-model",
        "parameters": {"temperature": 0.0},
        "price": {"input_usd_per_mtok": 1.0, "output_usd_per_mtok": 5.0},
        "fingerprint": "fp",
    }
    assert document["accuracy"] == pytest.approx(2 / 3)
    assert document["categories"] == {"billing": {"cases": 2, "accuracy": 0.5}, "general": {"cases": 1, "accuracy": 1.0}}
    # Its Judge scored no case
    assert document["judge_mean"] is None
    # 300 input tokens at $1 per million and 30 output tokens at $5 per million
    assert document["footprint"] == {
        "latency_p50_ms": 300.0,
        "latency_p95_ms": pytest.approx(390.0),
        "total_tokens": 330,
        "estimated_cost_usd": pytest.approx(0.00045),
    }
    assert document["cases"][1] == {
        "case_id": "b2",
        "expected_category": "billing",
        "predicted_category": "general",
        "success": False,
        "flaky": False,
        "judge_score": None,
        "difficulty": "easy",
        "votes": [{"category": "general", "latency_ms": 300.0, "input_tokens": 100, "output_tokens": 10}],
    }
    assert (document["source_commit"], document["created_at"]) == ("c0ffee", "2026-01-01T00:00:00Z")
    assert document["run_id"] == str(record.run_id)


def test_each_case_of_the_baseline_file_records_its_votes_after_its_outcome(tmp_path, record_factory):
    path = tmp_path / "baseline.json"

    write_baseline(record_factory({"b1": (B, (B, G, B))}), path)
    [case] = json.loads(path.read_text())["cases"]

    assert list(case) == [
        "case_id",
        "expected_category",
        "predicted_category",
        "success",
        "flaky",
        "judge_score",
        "difficulty",
        "votes",
    ]
    assert (case["predicted_category"], case["success"], case["flaky"]) == ("billing", True, True)
    assert [vote["category"] for vote in case["votes"]] == ["billing", "general", "billing"]


def test_a_judged_baseline_records_each_cases_judge_score_and_the_judge_mean_over_the_scored_cases(tmp_path, record_factory):
    record = record_factory({"b1": (B, B), "b2": (B, G), "g1": (G, G)}, judge_scores=[5, None, 4])
    path = tmp_path / "baseline.json"

    write_baseline(record, path)
    document = json.loads(path.read_text())

    assert document["judge_mean"] == 4.5
    assert [case["judge_score"] for case in document["cases"]] == [5, None, 4]
    assert list(document).index("judge_mean") == list(document).index("categories") + 1
    assert read_baseline(path) == record


def test_a_baseline_written_before_judge_scores_reads_with_no_judge_mean(tmp_path, record_factory):
    path = tmp_path / "baseline.json"
    write_baseline(record_factory({"b1": (B, B)}), path)
    document = json.loads(path.read_text())
    del document["judge_mean"], document["cases"][0]["judge_score"]
    path.write_text(json.dumps(document))

    baseline = read_baseline(path)

    assert not isinstance(baseline, OutdatedBaseline)
    assert baseline is not None
    assert baseline.judge_mean is None


# A Baseline file as Promotion wrote it before repeats: one prediction per case, and no votes
SCHEMA_1_BASELINE = {
    "schema_version": 1,
    "suite": {"name": "email-triage", "version": "sv"},
    "variant": {
        "prompt_file": "prompts/classifier_v1.yaml",
        "provider": "ollama",
        "model": "qwen2.5:7b",
        "parameters": {"temperature": 0.0},
        "price": {"input_usd_per_mtok": 0.0, "output_usd_per_mtok": 0.0},
        "fingerprint": "fp",
    },
    "run_id": "7811ed14-56e5-49f5-a2fb-51cd834e340b",
    "created_at": "2026-12-14T19:44:57.588813Z",
    "source_commit": "9b3fb150fa350d708c4e7e5359d62f58b31e492c",
    "accuracy": 1.0,
    "categories": {"billing": {"cases": 1, "accuracy": 1.0}},
    "footprint": {"latency_p50_ms": 812.5, "latency_p95_ms": 812.5, "total_tokens": 340, "estimated_cost_usd": 0.0},
    "cases": [
        {
            "case_id": "billing-001",
            "expected_category": "billing",
            "predicted_category": "billing",
            "success": True,
            "difficulty": "easy",
            "latency_ms": 812.5,
            "input_tokens": 300,
            "output_tokens": 40,
        }
    ],
}


def test_a_baseline_from_before_repeats_is_outdated(tmp_path):
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(SCHEMA_1_BASELINE))

    assert read_baseline(path) == OutdatedBaseline(schema_version=1)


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

    assert read_baseline(path) == OutdatedBaseline(schema_version=version)


@pytest.mark.parametrize(
    "content",
    ["{not json", json.dumps({"schema_version": 2, "suite": {"name": "email-triage"}}), "[]"],
    ids=["invalid JSON", "missing fields", "not an object"],
)
def test_a_malformed_baseline_is_a_usage_error_naming_the_file(tmp_path, content):
    path = tmp_path / "baseline.json"
    path.write_text(content)

    with pytest.raises(SuiteFileError, match=re.escape(str(path))):
        read_baseline(path)
