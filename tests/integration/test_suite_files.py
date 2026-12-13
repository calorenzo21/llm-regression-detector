from pathlib import Path

import pytest
from pydantic import ValidationError

from regression_detector.domain.models import Difficulty
from regression_detector.repositories.suite_files import file_hash, load_dataset, load_prompt

COMMITTED_DATASET = Path(__file__).parents[2] / "data" / "golden_dataset.jsonl"

PROMPT_YAML = """\
version: 1
timestamp: "2026-07-08T10:00:00Z"
system_prompt: |
  Classify emails.
few_shots:
  - email: "hello"
    category: general
    summary: "A greeting."
"""

CASE = (
    '{"id": "b-001", "email": "I was charged twice", "expected_category": "billing", '
    '"expected_summary": "A double charge.", "difficulty": "easy", "notes": "n"}'
)


def test_a_loaded_prompt_carries_its_hash(tmp_path):
    path = tmp_path / "p.yaml"
    path.write_text(PROMPT_YAML)
    prompt = load_prompt(str(path))
    assert prompt.version == 1
    assert prompt.hash == file_hash(str(path))


def test_the_hash_changes_with_the_content(tmp_path):
    path = tmp_path / "p.yaml"
    path.write_text(PROMPT_YAML)
    before = file_hash(str(path))
    path.write_text(PROMPT_YAML.replace("Classify", "Sort"))
    assert file_hash(str(path)) != before


def test_load_dataset_skips_blank_lines(tmp_path):
    path = tmp_path / "d.jsonl"
    path.write_text(f"{CASE}\n\n{CASE.replace('b-001', 'b-002')}\n")
    dataset = load_dataset(str(path))
    assert [case.id for case in dataset.cases] == ["b-001", "b-002"]
    assert dataset.hash == file_hash(str(path))


def test_load_dataset_fails_loudly_on_an_unknown_category(tmp_path):
    path = tmp_path / "d.jsonl"
    path.write_text(CASE.replace("billing", "invoices") + "\n")
    with pytest.raises(ValidationError):
        load_dataset(str(path))


def test_a_case_reads_its_difficulty_from_expected_difficulty(tmp_path):
    path = tmp_path / "d.jsonl"
    path.write_text(CASE.replace('"difficulty": "easy"', '"expected_difficulty": "hard"') + "\n")
    [case] = load_dataset(str(path)).cases
    assert case.difficulty is Difficulty.HARD


def test_the_committed_golden_dataset_loads():
    assert load_dataset(str(COMMITTED_DATASET)).cases
