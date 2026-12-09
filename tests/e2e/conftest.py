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

from regression_detector.cli import main
from regression_detector.config import Settings, get_settings
from regression_detector.loader import load_dataset
from regression_detector.models import CaseResult, Category, DatasetCase, EvalRun

from .fake_http import FakeHTTP, FakeOllama

ENV_TEST = Path(__file__).parents[2] / ".env.test"
OLLAMA_HOST = "http://ollama.test:11434"


def _settings_variables() -> list[str]:
    """The environment variable, or prefix, behind every setting."""
    names = []
    for name, field in Settings.model_fields.items():
        is_group = isinstance(field.annotation, type) and issubclass(field.annotation, BaseModel)
        names.append(f"{name}__" if is_group else name)
    return [n.upper() for n in names]


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run each test in an empty directory, configured only by .env.test.

    Settings exported in the developer's shell are removed and the repo's .env
    stays out of reach, so a test can't pick up a real webhook or API key.
    """
    variables = _settings_variables()
    for name in list(os.environ):
        if any(name.upper() == v or (v.endswith("__") and name.upper().startswith(v)) for v in variables):
            monkeypatch.delenv(name)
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
def run_cli(http: FakeHTTP, capsys: pytest.CaptureFixture[str]) -> Callable[..., CliResult]:
    def run(*args: str) -> CliResult:
        get_settings.cache_clear()  # each invocation is a fresh process in real use
        exit_code = main(list(args), transport=http)
        captured = capsys.readouterr()
        return CliResult(exit_code, captured.out, captured.err)

    return run


@dataclass(frozen=True)
class SuiteFiles:
    dataset: Path
    prompt: Path
    cases: list[DatasetCase]
    directory: Path

    def baseline(self, predicted: dict[str, Category]) -> Path:
        """Write a Baseline whose Run predicted `predicted[case_id]` for each case."""
        run_id = uuid.uuid4()
        run = EvalRun(
            id=run_id,
            timestamp=datetime(2026, 1, 1, tzinfo=UTC),
            model="baseline-model",
            prompt_version=1,
            prompt_hash="baseline-prompt-hash",
            dataset_version=load_dataset(str(self.dataset)).hash,
            result_cases=[
                CaseResult(
                    case_id=case.id,
                    run_id=run_id,
                    expected_category=case.expected_category,
                    predicted_category=predicted[case.id],
                    expected_summary=case.expected_summary,
                    predicted_summary="Baseline summary.",
                    success=predicted[case.id] == case.expected_category,
                    difficulty=case.expected_difficulty,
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
            expected_difficulty="easy",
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
