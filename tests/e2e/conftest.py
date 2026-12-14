"""End-to-end harness: the real CLI and real files in a temp directory, with fake HTTP."""

import json
import os
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import BaseModel
from typer.testing import CliRunner

from regression_detector.cli import Runtime, app
from regression_detector.cli.commands import UNEXPECTED_ERROR
from regression_detector.config import Settings, get_settings
from regression_detector.domain.models import CaseOutcome, CaseResult, Category, DatasetCase, Difficulty, Run
from regression_detector.domain.records import RunRecord, SuiteRecord, VariantRecord
from regression_detector.repositories.baseline_file import write_baseline
from regression_detector.repositories.suite_files import load_dataset, load_suite, load_variant

from .fake_http import FakeHTTP, FakeOllama

ENV_TEST = Path(__file__).parents[2] / ".env.test"
OLLAMA_HOST = "http://ollama.test:11434"


# Read before the settings groups existed. The CLI warns when it finds them.
RENAMED_VARIABLES = ("OLLAMA_MODEL", "OLLAMA_HOST", "JUDGE_MODEL", "SLACK_WEBHOOK_URL")


def _reads_settings(variable: str) -> bool:
    """Whether the CLI would read `variable` into its settings, or warn about it."""
    name = variable.upper()
    for field, info in Settings.model_fields.items():
        is_group = isinstance(info.annotation, type) and issubclass(info.annotation, BaseModel)
        if name == field.upper() or (is_group and name.startswith(f"{field.upper()}__")):
            return True
    return name in RENAMED_VARIABLES


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run each test in an empty directory, configured only by .env.test.

    Settings exported in the developer's shell are removed and the repo's .env
    stays out of reach, so a test can't pick up a real webhook or API key.
    """
    for name in list(os.environ):
        if _reads_settings(name):
            monkeypatch.delenv(name)
    # Rich styles text even off a terminal under these, which splits what the tests look for with escape codes
    for name in ("FORCE_COLOR", "TTY_COMPATIBLE"):
        monkeypatch.delenv(name, raising=False)
    for line in ENV_TEST.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            monkeypatch.setenv(key.strip(), value.strip())
    monkeypatch.setenv("LLM__OLLAMA_HOST", OLLAMA_HOST)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def http() -> Iterator[FakeHTTP]:
    fake = FakeHTTP()
    yield fake
    assert not fake.unscripted, f"Unscripted requests: {fake.unscripted}"


@pytest.fixture
def ollama(http: FakeHTTP) -> FakeOllama:
    """The Ollama server the tests' settings point at."""
    return http.ollama(OLLAMA_HOST)


@dataclass(frozen=True)
class CliResult:
    exit_code: int
    stdout: str
    stderr: str


@pytest.fixture
def run_cli(http: FakeHTTP) -> Callable[..., CliResult]:
    """Run the CLI through Typer's runner, with the fake transport under every client."""
    runner = CliRunner()

    def run(*args: str, crash_expected: bool = False) -> CliResult:
        get_settings.cache_clear()  # each invocation is a fresh process in real use
        result = runner.invoke(app, list(args), obj=Runtime(transport=http))
        # The runner turns a crash into exit code 1; a test must not mistake it for a handled error
        if result.exception is not None and not isinstance(result.exception, SystemExit):
            raise result.exception
        # gate turns a crash into exit code 4 and logs it; a test must not mistake that for a handled error either
        if UNEXPECTED_ERROR in result.stderr and not crash_expected:
            pytest.fail(f"The command crashed:\n{result.stderr}")
        return CliResult(result.exit_code, result.stdout, result.stderr)

    return run


@pytest.fixture
def compare(run_cli: Callable[..., CliResult], suite: "SuiteFiles") -> Callable[..., CliResult]:
    """compare-baseline of the temp Suite's prompt and dataset against `baseline`, with no HTML report."""

    def run(baseline: Path, *extra: str) -> CliResult:
        return run_cli(
            "compare-baseline",
            "--baseline",
            str(baseline),
            "--prompt",
            str(suite.prompt),
            "--dataset",
            str(suite.dataset),
            "--no-report",
            *extra,
        )

    return run


@dataclass(frozen=True)
class SuiteFiles:
    dataset: Path
    prompt: Path
    cases: list[DatasetCase]
    directory: Path

    def baseline(self, predicted: dict[str, Category], summary_score: int | None = None) -> Path:
        """Write a Baseline whose Run predicted `predicted[case_id]` for each case, and the Judge scored each `summary_score`."""
        run_id = uuid.uuid4()
        run = Run(
            id=run_id,
            timestamp=datetime(2026, 1, 1, tzinfo=UTC),
            model="baseline-model",
            prompt_version=1,
            prompt_hash="baseline-prompt-hash",
            dataset_hash=load_dataset(str(self.dataset)).hash,
            result_cases=[
                CaseResult(
                    case_id=case.id,
                    run_id=run_id,
                    expected_category=case.expected_category,
                    predicted_category=predicted[case.id],
                    expected_summary=case.expected_summary,
                    predicted_summary="Baseline summary.",
                    success=predicted[case.id] == case.expected_category,
                    difficulty=case.difficulty,
                    summary_score=summary_score,
                )
                for case in self.cases
            ],
        )
        path = self.directory / "baseline.json"
        path.write_text(run.model_dump_json(indent=2))
        return path

    def all_correct(self) -> dict[str, Category]:
        return {case.id: case.expected_category for case in self.cases}


@pytest.fixture
def suite(tmp_path: Path) -> SuiteFiles:
    """A four-case Golden dataset, one case per category, and a prompt."""
    cases = [
        DatasetCase(
            id=f"{category}-001",
            email=f"Email about {category}.",
            expected_category=category,
            expected_summary=f"The customer writes about {category}.",
            difficulty=Difficulty.EASY,
        )
        for category in Category
    ]
    dataset = tmp_path / "golden_dataset.jsonl"
    dataset.write_text("".join(case.model_dump_json() + "\n" for case in cases))
    prompt = tmp_path / "classifier_v1.yaml"
    prompt.write_text(
        json.dumps(
            {
                "version": 1,
                "timestamp": "2026-01-01T00:00:00Z",
                "system_prompt": "Classify the support email.",
                "few_shots": [],
            }
        )
    )
    return SuiteFiles(dataset=dataset, prompt=prompt, cases=cases, directory=tmp_path)


SUITE_YAML = """\
name: email-triage
categories: [billing, technical, account, general]
scorers:
  category: exact-match
"""
# Lenient enough that one Regression only warns
LENIENT_THRESHOLDS = "thresholds:\n  warning: 3\n  critical: 20\n  category_collapse: 60\n"

VARIANT_MODEL = "variant-model"


def variant_yaml(model: str = VARIANT_MODEL, temperature: float = 0) -> str:
    return f"prompt: prompts/classifier_v1.yaml\nprovider: ollama\nmodel: {model}\nparameters:\n  temperature: {temperature}\n"


@dataclass(frozen=True)
class SuiteDirectory:
    """The email-triage Suite in suites/ under the working directory, as the gate command finds it."""

    directory: Path
    cases: list[DatasetCase]

    @property
    def baseline_file(self) -> Path:
        return self.directory / "baseline.json"

    def variant(self, name: str, model: str, temperature: float = 0) -> Path:
        """Write another variant.yaml beside the Suite's own, on the same prompt."""
        path = self.directory / name
        path.write_text(variant_yaml(model, temperature))
        return path

    def baseline(self, predicted: dict[str, Category] | None = None, variant: Path | None = None) -> Path:
        """Write the Suite's Baseline: a Run of `variant`, the Suite's own by default, that predicted
        `predicted[case_id]` for each case, every case right by default."""
        predicted = predicted or self.all_correct()
        record = RunRecord(
            run_id=uuid.uuid4(),
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
            source_commit="baseline-commit",
            suite=SuiteRecord.of(load_suite(self.directory)),
            variant=VariantRecord.of(load_variant(variant or self.directory / "variant.yaml")),
            cases=tuple(
                CaseOutcome(
                    case_id=case.id,
                    expected_category=case.expected_category,
                    predicted_category=predicted[case.id],
                    success=predicted[case.id] == case.expected_category,
                    difficulty=case.difficulty,
                )
                for case in self.cases
            ),
        )
        write_baseline(record, self.baseline_file)
        return self.baseline_file

    def all_correct(self) -> dict[str, Category]:
        return {case.id: case.expected_category for case in self.cases}


@pytest.fixture
def email_triage(tmp_path: Path) -> SuiteDirectory:
    """A Suite of eight cases, two per category, with the default thresholds and a Variant on Ollama.

    One Regression is 12.5 points overall and 50 in its category.
    """
    directory = tmp_path / "suites" / "email-triage"
    (directory / "prompts").mkdir(parents=True)
    cases = [
        DatasetCase(
            id=f"{category}-00{number}",
            email=f"Email {number} about {category}.",
            expected_category=category,
            expected_summary=f"The customer writes about {category}.",
            difficulty=Difficulty.EASY,
        )
        for category in Category
        for number in (1, 2)
    ]
    (directory / "suite.yaml").write_text(SUITE_YAML)
    (directory / "golden_dataset.jsonl").write_text("".join(case.model_dump_json() + "\n" for case in cases))
    (directory / "prompts" / "classifier_v1.yaml").write_text(
        json.dumps({"version": 1, "timestamp": "2026-01-01T00:00:00Z", "system_prompt": "Classify the email.", "few_shots": []})
    )
    (directory / "variant.yaml").write_text(variant_yaml())
    return SuiteDirectory(directory=directory, cases=cases)


@pytest.fixture
def gate(run_cli: Callable[..., CliResult]) -> Callable[..., CliResult]:
    """gate email-triage, on a migrated Run history."""
    run_cli("db", "upgrade")

    def run(*extra: str, crash_expected: bool = False) -> CliResult:
        return run_cli("gate", "email-triage", *extra, crash_expected=crash_expected)

    return run
