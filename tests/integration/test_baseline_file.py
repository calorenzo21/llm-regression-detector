"""The Baseline file, including ones written before its fields took their glossary names."""

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

from regression_detector.domain.models import Run
from regression_detector.repositories.baseline_file import read_baseline

COMMITTED_BASELINE = Path(__file__).parents[2] / "baselines" / "baseline.json"


def test_the_committed_baseline_loads():
    baseline = read_baseline(str(COMMITTED_BASELINE))

    assert baseline.dataset_hash
    assert baseline.result_cases


def test_a_baseline_written_before_the_rename_loads_its_dataset_hash_from_dataset_version(tmp_path):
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

    assert read_baseline(str(path)).dataset_hash == "dataset-hash"
