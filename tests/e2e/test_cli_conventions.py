"""What every command shares: usage errors, --format json, and diagnostics on stderr."""

import json

import httpx2
import pytest

from .conftest import classify


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["no-such-command"],
        ["history", "--no-such-option"],
        ["history", "--limit", "many"],
        ["history", "--format", "xml"],
        ["gate", "email-triage", "--format", "xml"],
        ["promote", "email-triage", "--run"],
        ["db"],
        ["drift"],
    ],
)
def test_a_usage_error_exits_2(run_cli, args):
    result = run_cli(*args)

    assert result.exit_code == 2


@pytest.mark.parametrize(
    "command",
    [["history"], ["db", "upgrade"]],
)
def test_every_history_command_prints_only_json_under_format_json_even_when_verbose(run_cli, command):
    run_cli("db", "upgrade")

    result = run_cli(*command, "--format", "json", "--verbose")

    assert isinstance(json.loads(result.stdout), dict)


@pytest.mark.parametrize("command", ["gate", "history"])
def test_the_help_names_the_variable_behind_a_default(run_cli, command):
    result = run_cli(command, "--help")

    assert "$DB__URL" in result.stdout


def test_a_gate_writes_nothing_to_stderr_by_default(email_triage, ollama, gate):
    email_triage.baseline()
    classify(email_triage, ollama)

    result = gate()

    assert result.exit_code == 0
    assert result.stderr == ""


@pytest.mark.parametrize("output_format", ["text", "json"])
def test_verbose_logs_each_case_to_stderr(email_triage, ollama, gate, output_format):
    email_triage.baseline()
    classify(email_triage, ollama)

    result = gate("--verbose", "--format", output_format)

    assert "Case 1/8 billing-001: pass" in result.stderr
    assert "billing-001: pass" not in result.stdout


def test_under_format_json_an_error_leaves_stdout_empty_and_goes_to_stderr(email_triage, ollama, gate):
    classify(email_triage, ollama)
    ollama.fails_classification(email_triage.cases[0].email, httpx2.ConnectError("Connection refused"))

    result = gate("--format", "json")

    assert result.exit_code == 4
    assert result.stdout == ""
    assert "Could not reach Ollama" in result.stderr
