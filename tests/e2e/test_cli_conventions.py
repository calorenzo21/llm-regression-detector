"""What every command shares: usage errors, --format json, and diagnostics on stderr."""

import json
import re

import httpx
import pytest

# Pictographs, dingbats such as the check mark, and the selector that turns a symbol into an emoji
EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\ufe0f]")


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["no-such-command"],
        ["history", "--no-such-option"],
        ["history", "--limit", "many"],
        ["history", "--format", "xml"],
        ["run"],
        ["compare-baseline", "--prompt", "prompt.yaml"],
        ["db"],
    ],
)
def test_a_usage_error_exits_2(run_cli, args):
    result = run_cli(*args)

    assert result.exit_code == 2


@pytest.mark.parametrize(
    "command",
    [["history"], ["drift"], ["export-baseline", "--out", "baseline.json"], ["db", "upgrade"]],
)
def test_every_history_command_prints_only_json_under_format_json_even_when_verbose(run_cli, command):
    run_cli("db", "upgrade")

    result = run_cli(*command, "--format", "json", "--verbose")

    assert isinstance(json.loads(result.stdout), dict)


def _classify_every_case_correctly(suite, ollama):
    for case in suite.cases:
        ollama.classifies(case.email, case.expected_category)


@pytest.mark.parametrize("command", ["run", "compare-baseline"])
def test_a_gate_prints_only_json_under_format_json_even_when_verbose_and_alerting(suite, ollama, run_cli, command):
    # Every case regresses, so the gate alerts the console as well as logging each case
    baseline = suite.baseline(suite.all_correct())
    run_cli("db", "upgrade")
    if command == "run":
        _classify_every_case_correctly(suite, ollama)
        run_cli("run", "--prompt", str(suite.prompt), "--dataset", str(suite.dataset), "--no-report")
    for case in suite.cases:
        ollama.classifies(case.email, "general" if case.expected_category != "general" else "billing")
    extra = ["--baseline", str(baseline)] if command == "compare-baseline" else []

    result = run_cli(
        command,
        *extra,
        "--prompt",
        str(suite.prompt),
        "--dataset",
        str(suite.dataset),
        "--no-report",
        "--format",
        "json",
        "--verbose",
    )

    assert json.loads(result.stdout)["status"] == "critical"


@pytest.mark.parametrize(
    ("command", "variable"), [(["run"], "$LLM__MODEL"), (["compare-baseline"], "$LLM__MODEL"), (["history"], "$DB__URL")]
)
def test_the_help_names_the_variable_behind_a_default(run_cli, command, variable):
    result = run_cli(*command, "--help")

    assert variable in result.stdout


def test_a_gate_writes_nothing_to_stderr_by_default(suite, ollama, compare):
    _classify_every_case_correctly(suite, ollama)

    result = compare(suite.baseline(suite.all_correct()))

    assert result.exit_code == 0
    assert result.stderr == ""


@pytest.mark.parametrize("output_format", ["text", "json"])
def test_verbose_logs_each_case_to_stderr(suite, ollama, compare, output_format):
    _classify_every_case_correctly(suite, ollama)

    result = compare(suite.baseline(suite.all_correct()), "--verbose", "--format", output_format)

    assert "Case 1/4 billing-001: pass" in result.stderr
    assert "billing-001: pass" not in result.stdout


def test_under_format_json_an_error_leaves_stdout_empty_and_goes_to_stderr(suite, ollama, compare):
    ollama.fails_classification(suite.cases[0].email, httpx.ConnectError("Connection refused"))

    result = compare(suite.baseline(suite.all_correct()), "--format", "json")

    assert result.exit_code == 1
    assert result.stdout == ""
    assert "Could not reach Ollama" in result.stderr


def test_a_gate_reports_in_text_without_emoji(suite, ollama, run_cli, monkeypatch):
    # A critical drop that also trips drift, alerts the console and writes the report
    monkeypatch.setenv("DRIFT_WINDOW", "2")
    run_cli("db", "upgrade")
    _classify_every_case_correctly(suite, ollama)
    run_cli("run", "--prompt", str(suite.prompt), "--dataset", str(suite.dataset))
    for case in suite.cases:
        ollama.classifies(case.email, "general")

    result = run_cli("run", "--prompt", str(suite.prompt), "--dataset", str(suite.dataset), "--verbose")

    assert result.exit_code == 2
    assert "Report: " in result.stdout
    assert "Drift detected: " in result.stdout
    assert not EMOJI.findall(result.stdout + result.stderr)
