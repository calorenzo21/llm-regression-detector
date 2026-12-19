"""The files of a Suite directory: suite.yaml, the Golden dataset, the prompts and variant.yaml."""

import re
from pathlib import Path

import pytest

from regression_detector.domain.models import Category, Difficulty, Price
from regression_detector.domain.suite import JudgeScorer, PromotionDriftPolicy, Provider, Thresholds
from regression_detector.exceptions import SuiteFileError, UsageError
from regression_detector.repositories.suite_files import file_hash, load_dataset, load_prompt, load_suite, load_variant

COMMITTED_SUITE = Path(__file__).parents[2] / "suites" / "email-triage"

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

SUITE_YAML = """\
name: triage
categories: [billing, technical]
scorers:
  category: exact-match
thresholds:
  warning: 2
  critical: 10
  category_collapse: 30
"""

# suite.yaml with a Judge Scorer
JUDGED_SUITE_YAML = SUITE_YAML.replace(
    "  category: exact-match\n",
    "  category: exact-match\n"
    "  judge:\n"
    "    provider: ollama\n"
    "    model: llama3.1:8b\n"
    "    rubric: |\n"
    "      Grade the summary from 1 to 5.\n"
    "      Judge it against the email.\n",
)

VARIANT_YAML = """\
prompt: prompts/classifier_v1.yaml
provider: ollama
model: qwen2.5:7b
parameters:
  temperature: 0.2
"""


@pytest.fixture
def suite_dir(tmp_path: Path) -> Path:
    """A valid Suite named triage, which each test breaks in one place."""
    directory = tmp_path / "triage"
    (directory / "prompts").mkdir(parents=True)
    (directory / "suite.yaml").write_text(SUITE_YAML)
    (directory / "golden_dataset.jsonl").write_text(f"{CASE}\n{CASE.replace('b-001', 't-001').replace('billing', 'technical')}\n")
    (directory / "prompts" / "classifier_v1.yaml").write_text(PROMPT_YAML)
    (directory / "variant.yaml").write_text(VARIANT_YAML)
    return directory


def test_a_suite_loads_its_categories_thresholds_and_golden_dataset(suite_dir):
    suite = load_suite(suite_dir)

    assert suite.name == "triage"
    assert suite.categories == (Category.BILLING, Category.TECHNICAL)
    assert suite.thresholds == Thresholds(warning=2, critical=10, category_collapse=30)
    assert [case.id for case in suite.golden_dataset.cases] == ["b-001", "t-001"]


def test_thresholds_default_to_3_8_and_25_points(suite_dir):
    (suite_dir / "suite.yaml").write_text(SUITE_YAML[: SUITE_YAML.index("thresholds:")])

    assert load_suite(suite_dir).thresholds == Thresholds(warning=3, critical=8, category_collapse=25)


def test_a_suite_reads_how_many_times_each_case_repeats(suite_dir):
    (suite_dir / "suite.yaml").write_text(SUITE_YAML + "repeats: 5\n")

    assert load_suite(suite_dir).repeats == 5


def test_each_case_repeats_3_times_by_default(suite_dir):
    assert load_suite(suite_dir).repeats == 3


def test_a_suite_reads_its_judge_with_its_rubric_provider_and_model(suite_dir):
    (suite_dir / "suite.yaml").write_text(JUDGED_SUITE_YAML)

    assert load_suite(suite_dir).scorers.judge == JudgeScorer(
        provider=Provider.OLLAMA,
        model="llama3.1:8b",
        rubric="Grade the summary from 1 to 5.\nJudge it against the email.\n",
    )


def test_a_suite_that_declares_no_judge_has_none(suite_dir):
    assert load_suite(suite_dir).scorers.judge is None


def test_judge_thresholds_default_to_a_drop_of_0_3_to_warn_and_0_6_to_block(suite_dir):
    thresholds = load_suite(suite_dir).thresholds

    assert (thresholds.judge_mean_warning, thresholds.judge_mean_critical) == (0.3, 0.6)


def test_a_suite_reads_its_promotion_drift_window_and_threshold(suite_dir):
    (suite_dir / "suite.yaml").write_text(SUITE_YAML + "promotion_drift:\n  window: 5\n  threshold: 6\n")

    assert load_suite(suite_dir).promotion_drift == PromotionDriftPolicy(window=5, threshold=6)


def test_promotion_drift_spans_7_baselines_and_flags_a_fall_past_8_points_by_default(suite_dir):
    assert load_suite(suite_dir).promotion_drift == PromotionDriftPolicy(window=7, threshold=8)


def test_a_variant_loads_its_prompt_from_a_path_relative_to_itself(suite_dir):
    variant = load_variant(suite_dir / "variant.yaml")

    assert (variant.provider, variant.model, variant.parameters.temperature) == (Provider.OLLAMA, "qwen2.5:7b", 0.2)
    assert variant.prompt_file == "prompts/classifier_v1.yaml"
    assert variant.prompt.system_prompt == "Classify emails.\n"


PRICE_YAML = "price:\n  input_usd_per_mtok: 1\n  output_usd_per_mtok: 5\n"


@pytest.mark.parametrize(
    ("declared", "price"),
    [(PRICE_YAML, Price(input_usd_per_mtok=1, output_usd_per_mtok=5)), ("", None)],
    ids=["declared", "not declared"],
)
def test_a_variant_reads_its_price_in_usd_per_million_tokens(suite_dir, declared, price):
    (suite_dir / "variant.yaml").write_text(VARIANT_YAML + declared)

    assert load_variant(suite_dir / "variant.yaml").price == price


@pytest.mark.parametrize(
    ("file", "content", "message"),
    [
        ("suite.yaml", "name: [triage", "suite.yaml is not valid YAML"),
        ("suite.yaml", SUITE_YAML.replace("warning: 2", "warning: 200"), "thresholds.warning"),
        ("suite.yaml", SUITE_YAML + "retries: 3\n", "retries"),
        ("suite.yaml", SUITE_YAML + "repeats: 0\n", "repeats"),
        ("suite.yaml", SUITE_YAML.replace("[billing, technical]", "[billing, refunds]"), "categories"),
        ("suite.yaml", SUITE_YAML.replace("exact-match", "fuzzy"), "scorers.category"),
        ("suite.yaml", SUITE_YAML.replace("name: triage", "name: email-triage"), "names the Suite email-triage"),
        ("suite.yaml", SUITE_YAML.replace("billing, technical", "technical"), "b-001 expects billing"),
        ("suite.yaml", JUDGED_SUITE_YAML.replace("provider: ollama", "provider: openai"), "scorers.judge.provider"),
        ("suite.yaml", JUDGED_SUITE_YAML[: JUDGED_SUITE_YAML.index("    rubric:")], "scorers.judge.rubric"),
        ("suite.yaml", SUITE_YAML + "  judge_mean_critical: 0\n", "thresholds.judge_mean_critical"),
        ("suite.yaml", SUITE_YAML + "promotion_drift:\n  window: 1\n", "promotion_drift.window"),
        ("suite.yaml", SUITE_YAML + "promotion_drift:\n  moving_average: 0.85\n", "promotion_drift.moving_average"),
        ("golden_dataset.jsonl", CASE.replace("billing", "invoices") + "\n", "golden_dataset.jsonl line 1"),
        ("golden_dataset.jsonl", f"{CASE}\n{CASE}\n", "b-001 appears more than once"),
        ("golden_dataset.jsonl", "", "has no cases"),
    ],
    ids=[
        "invalid YAML",
        "threshold out of range",
        "unknown key",
        "no repeats",
        "unknown category",
        "unknown Scorer",
        "name of another directory",
        "case of an undeclared category",
        "unknown Judge provider",
        "Judge without a rubric",
        "Judge threshold of no drop",
        "Promotion drift window of one Baseline",
        "unknown Promotion drift key",
        "case of an unknown category",
        "duplicate case id",
        "empty Golden dataset",
    ],
)
def test_a_malformed_suite_is_a_usage_error_naming_the_problem(suite_dir, file, content, message):
    (suite_dir / file).write_text(content)

    with pytest.raises(SuiteFileError, match=re.escape(message)) as raised:
        load_suite(suite_dir)

    assert isinstance(raised.value, UsageError)


def test_a_directory_without_suite_yaml_is_no_suite(tmp_path):
    with pytest.raises(SuiteFileError, match=re.escape("suite.yaml")):
        load_suite(tmp_path / "missing")


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (VARIANT_YAML.replace("ollama", "openai"), "provider"),
        (VARIANT_YAML.replace("temperature", "top_k"), "parameters.top_k"),
        (VARIANT_YAML.replace("classifier_v1", "classifier_v9"), "classifier_v9.yaml"),
        ("prompt: prompts/classifier_v1.yaml\n", "model"),
        (VARIANT_YAML + PRICE_YAML.replace(": 1", ": -1"), "price.input_usd_per_mtok"),
        (VARIANT_YAML + "price:\n  input_usd_per_mtok: 1\n", "price.output_usd_per_mtok"),
    ],
    ids=["unknown provider", "unknown parameter", "missing prompt file", "no model", "negative price", "half a price"],
)
def test_a_malformed_variant_is_a_usage_error_naming_the_problem(suite_dir, content, message):
    (suite_dir / "variant.yaml").write_text(content)

    with pytest.raises(SuiteFileError, match=re.escape(message)):
        load_variant(suite_dir / "variant.yaml")


def test_a_malformed_prompt_is_a_usage_error(suite_dir):
    (suite_dir / "prompts" / "classifier_v1.yaml").write_text("system_prompt: [unclosed")

    with pytest.raises(SuiteFileError, match=re.escape("classifier_v1.yaml")):
        load_variant(suite_dir / "variant.yaml")


def test_the_committed_email_triage_suite_and_variant_load():
    suite = load_suite(COMMITTED_SUITE)
    # Whatever prompt it points at: a PR that changes the Variant changes variant.yaml, not this test
    load_variant(COMMITTED_SUITE / "variant.yaml")

    assert suite.name == "email-triage"
    assert len(suite.golden_dataset.cases) == 40
    assert suite.thresholds == Thresholds(warning=3, critical=8, category_collapse=25)
    assert suite.promotion_drift == PromotionDriftPolicy(window=7, threshold=8)
    assert suite.scorers.judge is not None
    # On Ollama like the Variant, so a Run needs no API key, on another model family than the Variant's
    assert (suite.scorers.judge.provider, suite.scorers.judge.model) == (Provider.OLLAMA, "llama3.2:3b")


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
    with pytest.raises(SuiteFileError, match=re.escape("d.jsonl line 1")):
        load_dataset(str(path))


def test_a_case_reads_its_difficulty_from_expected_difficulty(tmp_path):
    path = tmp_path / "d.jsonl"
    path.write_text(CASE.replace('"difficulty": "easy"', '"expected_difficulty": "hard"') + "\n")
    [case] = load_dataset(str(path)).cases
    assert case.difficulty is Difficulty.HARD
