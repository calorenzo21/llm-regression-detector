"""End-to-end harness: the real CLI and real files in a temp directory, with fake HTTP and a fake clock."""

import asyncio
import json
import os
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import cycle
from pathlib import Path

import pytest
from pydantic import BaseModel
from typer.testing import CliRunner

from regression_detector.cli import Runtime, app
from regression_detector.cli.commands import UNEXPECTED_ERROR
from regression_detector.config import DRIFT_VARIABLES, MODEL_VARIABLES, RENAMED_VARIABLES, Settings, get_settings
from regression_detector.domain.models import CallStats, CaseOutcome, Category, DatasetCase, Difficulty, Vote
from regression_detector.domain.records import RunRecord, SuiteRecord, VariantRecord
from regression_detector.repositories.baseline_file import write_baseline
from regression_detector.repositories.suite_files import load_suite, load_variant

from .fake_http import FakeAnthropic, FakeHTTP, FakeOllama

ENV_TEST = Path(__file__).parents[2] / ".env.test"
OLLAMA_HOST = "http://ollama.test:11434"
# The key the fake Messages API accepts, which no output may ever show
ANTHROPIC_API_KEY = "sk-ant-api03-test-key-never-printed"


# No longer read: the CLI warns when it finds them
NO_LONGER_READ = (*RENAMED_VARIABLES, *MODEL_VARIABLES, *DRIFT_VARIABLES)


def _reads_settings(variable: str) -> bool:
    """Whether the CLI would read `variable` into its settings, or warn about it."""
    name = variable.upper()
    for field, info in Settings.model_fields.items():
        is_group = isinstance(info.annotation, type) and issubclass(info.annotation, BaseModel)
        if name == field.upper() or (is_group and name.startswith(f"{field.upper()}__")):
            return True
    return name in NO_LONGER_READ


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


@pytest.fixture
def anthropic(http: FakeHTTP, monkeypatch: pytest.MonkeyPatch) -> FakeAnthropic:
    """Anthropic's Messages API, with its key in the tests' settings."""
    monkeypatch.setenv("LLM__ANTHROPIC_API_KEY", ANTHROPIC_API_KEY)
    return http.anthropic(ANTHROPIC_API_KEY)


@dataclass(frozen=True)
class CliResult:
    exit_code: int
    stdout: str
    stderr: str


class Clock:
    """What the CLI's retries wait on: it records each wait in seconds and returns at once."""

    def __init__(self) -> None:
        self.waits: list[float] = []

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        await asyncio.sleep(0)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def run_cli(http: FakeHTTP, clock: Clock) -> Callable[..., CliResult]:
    """Run the CLI through Typer's runner, with the fake transport under every client and the fake clock under every
    retry."""
    runner = CliRunner()

    def run(*args: str, crash_expected: bool = False) -> CliResult:
        get_settings.cache_clear()  # each invocation is a fresh process in real use
        result = runner.invoke(app, list(args), obj=Runtime(transport=http, sleep=clock.sleep))
        # The runner turns a crash into exit code 1; a test must not mistake it for a handled error
        if result.exception is not None and not isinstance(result.exception, SystemExit):
            raise result.exception
        # gate turns a crash into exit code 4 and logs it; a test must not mistake that for a handled error either
        if UNEXPECTED_ERROR in result.stderr and not crash_expected:
            pytest.fail(f"The command crashed:\n{result.stderr}")
        return CliResult(result.exit_code, result.stdout, result.stderr)

    return run


SUITE_YAML = """\
name: email-triage
categories: [billing, technical, account, general]
scorers:
  category: exact-match
"""
# Lenient enough that one Regression only warns
LENIENT_THRESHOLDS = "thresholds:\n  warning: 3\n  critical: 20\n  category_collapse: 60\n"

JUDGE_MODEL = "claude-sonnet-5-5"
JUDGE_RUBRIC = "Grade the summary from 1 to 5.\n"


def judge_yaml(provider: str = "anthropic", model: str = JUDGE_MODEL) -> str:
    """A Judge Scorer under suite.yaml's scorers, on `provider` and `model`, with JUDGE_RUBRIC."""
    rubric = "".join(f"      {line}\n" for line in JUDGE_RUBRIC.splitlines())
    return f"  judge:\n    provider: {provider}\n    model: {model}\n    rubric: |\n{rubric}"


VARIANT_MODEL = "variant-model"


def variant_yaml(
    model: str = VARIANT_MODEL,
    temperature: float | None = 0,
    price: tuple[float, float] | None = None,
    provider: str = "ollama",
) -> str:
    """A variant.yaml on the Suite's prompt; `price` is in USD per million input and output tokens.

    A temperature of None leaves the parameters out.
    """
    declared = f"prompt: prompts/classifier_v1.yaml\nprovider: {provider}\nmodel: {model}\n"
    if temperature is not None:
        declared += f"parameters:\n  temperature: {temperature}\n"
    if price is not None:
        declared += f"price:\n  input_usd_per_mtok: {price[0]}\n  output_usd_per_mtok: {price[1]}\n"
    return declared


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

    def priced(self, price: tuple[float, float]) -> None:
        """Declare a Price in the Suite's variant.yaml, in USD per million input and output tokens."""
        (self.directory / "variant.yaml").write_text(variant_yaml(price=price))

    def declares_only(self, categories: Sequence[Category], thresholds: str = "") -> None:
        """Declare only `categories` in suite.yaml, with `thresholds`, and drop every other category's cases."""
        declared = ", ".join(categories)
        (self.directory / "suite.yaml").write_text(
            SUITE_YAML.replace("[billing, technical, account, general]", f"[{declared}]") + thresholds
        )
        self.cases[:] = [case for case in self.cases if case.expected_category in categories]
        (self.directory / "golden_dataset.jsonl").write_text("".join(case.model_dump_json() + "\n" for case in self.cases))

    def judged_by(self, provider: str = "anthropic", model: str = JUDGE_MODEL, thresholds: str = "") -> None:
        """Declare a Judge in suite.yaml, on `provider` and `model` with JUDGE_RUBRIC, and `thresholds`."""
        (self.directory / "suite.yaml").write_text(SUITE_YAML + judge_yaml(provider, model) + thresholds)

    def add_cases(self, count: int) -> None:
        """Append `count` cases to the Golden dataset, the categories in turn."""
        added = [_case(f"extra-{number:03}", category) for number, category in zip(range(1, count + 1), cycle(Category))]
        with (self.directory / "golden_dataset.jsonl").open("a") as dataset:
            dataset.writelines(case.model_dump_json() + "\n" for case in added)
        self.cases.extend(added)

    def baseline(
        self,
        predicted: dict[str, Category | tuple[Category, ...]] | None = None,
        variant: Path | None = None,
        call: CallStats | None = None,
        judge_scores: int | dict[str, int] | None = None,
    ) -> Path:
        """Write the Suite's Baseline: a Run of `variant`, the Suite's own by default, whose repeats of each
        case all voted `predicted[case_id]`, every case right by default; a tuple is each repeat's vote in
        turn. Every call measured `call`; without it, the calls measured nothing. The Judge gave every case
        `judge_scores`, or each case its score by id; without them, it scored nothing."""
        suite = load_suite(self.directory)
        predicted = {**self.all_correct(), **(predicted or {})}
        # CallStats names its figures as a vote records them
        measured = call.model_dump() if call is not None else {}

        def votes(case_id: str) -> tuple[Vote, ...]:
            voted = predicted[case_id]
            categories = voted if isinstance(voted, tuple) else (voted,) * suite.repeats
            return tuple(Vote(category=category, **measured) for category in categories)

        record = RunRecord(
            run_id=uuid.uuid4(),
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
            source_commit="baseline-commit",
            suite=SuiteRecord.of(suite),
            variant=VariantRecord.of(load_variant(variant or self.directory / "variant.yaml")),
            cases=tuple(
                CaseOutcome(
                    case_id=case.id,
                    expected_category=case.expected_category,
                    difficulty=case.difficulty,
                    votes=votes(case.id),
                    judge_score=judge_scores if isinstance(judge_scores, int) else (judge_scores or {}).get(case.id),
                )
                for case in self.cases
            ),
        )
        write_baseline(record, self.baseline_file)
        return self.baseline_file

    def baseline_from_before_repeats(self) -> Path:
        """Write the Suite's Baseline, every case right, as Promotion wrote it before repeats:
        schema version 1, each case with one prediction and its call's figures, and no votes."""
        document = json.loads(self.baseline(call=CallStats(latency_ms=200, input_tokens=100, output_tokens=20)).read_text())
        document["schema_version"] = 1
        for case in document["cases"]:
            vote = case.pop("votes")[0]
            del case["flaky"], vote["category"]
            case.update(vote)
        self.baseline_file.write_text(json.dumps(document, indent=2))
        return self.baseline_file

    def all_correct(self) -> dict[str, Category]:
        return {case.id: case.expected_category for case in self.cases}


def classify(
    suite: SuiteDirectory,
    provider: FakeOllama | FakeAnthropic,
    as_category: Category | None = None,
    except_for: dict[str, Category] | None = None,
) -> None:
    """Script every case of `suite`: right, or as `as_category`; `except_for` maps case ids to their own answer."""
    for case in suite.cases:
        category = (except_for or {}).get(case.id, as_category or case.expected_category)
        provider.classifies(case.email, category)


def _case(case_id: str, category: Category) -> DatasetCase:
    return DatasetCase(
        id=case_id,
        email=f"Email {case_id} about {category}.",
        expected_category=category,
        expected_summary=f"The customer writes about {category}.",
        difficulty=Difficulty.EASY,
    )


@pytest.fixture
def email_triage(tmp_path: Path) -> SuiteDirectory:
    """A Suite of eight cases, two per category, with the default thresholds and repeats, and a Variant on Ollama.

    One Regression is 12.5 points overall and 50 in its category.
    """
    directory = tmp_path / "suites" / "email-triage"
    (directory / "prompts").mkdir(parents=True)
    cases = [_case(f"{category}-00{number}", category) for category in Category for number in (1, 2)]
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
