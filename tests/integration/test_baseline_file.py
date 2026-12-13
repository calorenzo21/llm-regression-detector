"""The Baseline file: the committed one, written before its fields took their glossary names, still loads."""

from pathlib import Path

from regression_detector.repositories.baseline_file import read_baseline

COMMITTED_BASELINE = Path(__file__).parents[2] / "baselines" / "baseline.json"


def test_the_committed_baseline_loads_its_dataset_hash_from_the_old_field_name():
    baseline = read_baseline(str(COMMITTED_BASELINE))

    assert baseline.dataset_hash == "7fff44b81bdd8e9459b139743114dbb5dd981acd899fba31d6dc7634603fa679"
    assert len(baseline.result_cases) == 40
