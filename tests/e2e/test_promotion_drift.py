"""drift promotion SUITE end to end: the trend of the Baselines in the git history of the Suite's baseline.json.

Drift never blocks: it exits 0 whatever the trend, 2 on a usage error and 4 on an infrastructure error.
"""

import json
import subprocess
from pathlib import Path

import httpx2
import pytest

from regression_detector.domain.models import Category

from .conftest import SUITE_YAML, SuiteDirectory

WEBHOOK = "https://hooks.slack.test/services/T000/B000/secret-token"
REPORT = Path("reports/email-triage.promotion-drift.md")


def _git(*args: str) -> str:
    """git in the working directory, a throwaway repository: no signing, no hooks, and an author of its own."""
    config = [
        *("-c", "user.name=Test", "-c", "user.email=test@example.com"),
        *("-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"),
    ]
    return subprocess.run(["git", *config, *args], check=True, capture_output=True, text=True).stdout.strip()


def _commit(message: str) -> str:
    _git("add", ".")
    _git("commit", "--quiet", "-m", message)
    return _git("rev-parse", "HEAD")


@pytest.fixture
def repo(email_triage: SuiteDirectory) -> SuiteDirectory:
    """The working directory as a git repository whose first commit holds the email-triage Suite, without a Baseline."""
    _git("init", "--quiet")
    _commit("Add the Suite")
    return email_triage


def _promote(suite: SuiteDirectory, wrong: int) -> str:
    """Commit a Baseline of the Suite whose first `wrong` cases fail, and return its commit. One case is 12.5 points."""
    suite.baseline(
        predicted={
            case.id: Category.GENERAL if case.expected_category is not Category.GENERAL else Category.BILLING
            for case in suite.cases[:wrong]
        }
    )
    return _commit(f"Promote a Baseline with {wrong} cases wrong")


@pytest.fixture
def slack(http, monkeypatch):
    """The Slack webhook the tests' settings point at."""
    monkeypatch.setenv("SLACK__WEBHOOK_URL", WEBHOOK)
    return http.slack_webhook(WEBHOOK)


@pytest.fixture
def drift(run_cli):
    """drift promotion email-triage."""

    def run(*extra: str):
        return run_cli("drift", "promotion", "email-triage", *extra)

    return run


def test_a_sustained_decline_alerts_slack_and_still_passes(repo, slack, drift):
    commits = [_promote(repo, wrong) for wrong in (0, 1, 2)]

    result = drift()

    assert result.exit_code == 0
    [alert] = slack.messages
    lines = alert.splitlines()
    assert lines[0] == "*Promotion drift in Suite email-triage: accuracy fell 25.00 pts across the last 3 Baselines*"
    assert "Each Baseline, the oldest first: 100.00% → 87.50% → 75.00%" in lines
    assert f"From commit {commits[0][:12]}" in alert
    assert f"to commit {commits[-1][:12]}" in alert


def test_a_steady_trend_sends_nothing_to_slack(repo, slack, drift):
    for wrong in (1, 1, 1):
        _promote(repo, wrong)

    result = drift()

    assert result.exit_code == 0
    assert (
        "No Promotion drift: accuracy did not fall across the last 3 Baselines (+0.00 pts), "
        "within the 8 pts threshold." in result.stdout
    )
    assert slack.messages == []


def test_the_trend_lists_each_baseline_with_the_commit_that_promoted_it(repo, slack, drift):
    commits = [_promote(repo, wrong) for wrong in (0, 1)]

    result = drift()

    lines = result.stdout.splitlines()
    assert next(line for line in lines if commits[0][:12] in line).split()[-1] == "100.00%"
    assert next(line for line in lines if commits[1][:12] in line).split()[-3:] == ["87.50%", "-12.50", "pts"]
    assert "Promotion drift: accuracy fell 12.50 pts across the last 2 Baselines, past the 8 pts threshold." in result.stdout


def test_a_single_baseline_is_too_short_a_history_to_alert_on(repo, slack, drift):
    _promote(repo, wrong=0)

    result = drift()

    assert result.exit_code == 0
    assert "Too few Baselines for a trend: there is one, the Suite's first." in result.stdout
    assert slack.messages == []


def test_the_trend_starts_after_the_suite_version_last_changed(repo, slack, drift):
    for wrong in (0, 1, 2):
        _promote(repo, wrong)
    repo.add_cases(1)
    _promote(repo, wrong=2)

    result = drift()

    assert result.exit_code == 0
    assert (
        "Too few Baselines for a trend: there is one, and the Baseline before it measured another Suite version." in result.stdout
    )
    assert slack.messages == []


def test_the_window_and_threshold_come_from_suite_yaml_and_leave_the_baselines_comparable(repo, slack, drift):
    for wrong in (0, 0, 1, 2):
        _promote(repo, wrong)
    (repo.directory / "suite.yaml").write_text(SUITE_YAML + "promotion_drift:\n  window: 2\n  threshold: 12.5\n")
    _commit("Narrow the Promotion drift window")

    result = drift()

    # The last two Baselines fell 12.5 points: exactly the threshold, so not past it
    assert result.exit_code == 0
    assert (
        "No Promotion drift: accuracy fell 12.50 pts across the last 2 Baselines, within the 12.5 pts threshold." in result.stdout
    )
    assert slack.messages == []


def test_without_a_webhook_the_alert_goes_to_the_console(repo, drift):
    for wrong in (0, 1, 2):
        _promote(repo, wrong)

    result = drift()

    assert result.exit_code == 0
    assert "Promotion drift in Suite email-triage: accuracy fell 25.00 pts across the last 3 Baselines\n" in result.stdout


def test_under_format_json_stdout_holds_only_the_json_and_a_console_alert_goes_to_stderr(repo, drift):
    commits = [_promote(repo, wrong) for wrong in (0, 1, 2)]

    result = drift("--format", "json")

    report = json.loads(result.stdout)
    assert result.exit_code == 0
    assert report["suite"] == "email-triage"
    assert (report["window"], report["threshold"]) == (7, 8)
    assert [(baseline["commit"], baseline["accuracy"]) for baseline in report["baselines"]] == [
        (commits[0], 1.0),
        (commits[1], 0.875),
        (commits[2], 0.75),
    ]
    assert report["start"] == "first_baseline"
    assert (report["fall"], report["detected"]) == (25, True)
    assert report["report"] == str(REPORT)
    assert report["alert"]["lines"][0] == (
        "*Promotion drift in Suite email-triage: accuracy fell 25.00 pts across the last 3 Baselines*"
    )
    assert "Promotion drift in Suite email-triage" in result.stderr


def test_under_format_json_a_steady_trend_has_no_alert(repo, slack, drift):
    for wrong in (1, 1):
        _promote(repo, wrong)

    report = json.loads(drift("--format", "json").stdout)

    assert (report["fall"], report["detected"], report["alert"]) == (0, False, None)


def test_the_markdown_report_shows_the_trend_for_the_pr_comment(repo, drift):
    commits = [_promote(repo, wrong) for wrong in (0, 1, 2)]

    drift()

    report = REPORT.read_text()
    assert report.startswith("## Promotion drift: email-triage\n")
    assert "🚨 **Promotion drift**: accuracy fell 25.00 pts across the last 3 Baselines, past the 8 pts threshold." in report
    # GitHub links a commit named in full
    rows = [line for line in report.splitlines() if line.startswith(f"| {commits[2]} |")]
    assert len(rows) == 1
    assert rows[0].endswith("| 75.00% | -12.50 pts |")


# --- 2: usage error ----------------------------------------------------------


def test_outside_a_git_repository_is_a_usage_error(email_triage, drift):
    result = drift()

    assert result.exit_code == 2
    assert "is not in a git repository" in result.stderr


def test_a_shallow_clone_is_a_usage_error_that_asks_for_the_whole_history(repo, drift, tmp_path_factory, monkeypatch):
    for wrong in (0, 1):
        _promote(repo, wrong)
    clone = tmp_path_factory.mktemp("clone")
    subprocess.run(["git", "clone", "--quiet", "--depth", "1", f"file://{Path.cwd()}", str(clone)], check=True)
    monkeypatch.chdir(clone)

    result = drift()

    assert result.exit_code == 2
    assert "fetch-depth: 0" in result.stderr


@pytest.mark.parametrize("args", [["no-such-suite"], ["email-triage", "--format", "xml"]], ids=["no Suite", "unknown format"])
def test_bad_arguments_are_a_usage_error(repo, run_cli, args):
    result = run_cli("drift", "promotion", *args)

    assert result.exit_code == 2


# --- 4: infrastructure error -------------------------------------------------


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ({"status": 500}, "Slack answered HTTP 500"),
        ({"error": httpx2.ConnectError("Connection refused")}, "could not reach Slack (ConnectError)"),
    ],
    ids=["refused", "unreachable"],
)
def test_an_alert_slack_does_not_take_exits_4_after_reporting_the_trend(repo, http, drift, monkeypatch, failure, reason):
    monkeypatch.setenv("SLACK__WEBHOOK_URL", WEBHOOK)
    http.slack_webhook(WEBHOOK, **failure)
    for wrong in (0, 1, 2):
        _promote(repo, wrong)

    result = drift()

    assert result.exit_code == 4
    assert "Promotion drift: accuracy fell 25.00 pts" in result.stdout
    assert f"The Promotion drift alert was not delivered: {reason}." in result.stderr
    assert "secret-token" not in result.stdout + result.stderr
