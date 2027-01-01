"""Exercise the real Git comparison and pytest-cov runner in a disposable repository."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.coverage_report import SOURCE, changed_lines, commit, git

ROOT = Path(__file__).resolve().parents[2]


def snapshot():
    git("add", ".")
    git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "fixture")
    return commit("HEAD")


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for key in os.environ.copy():
        if key.startswith(("GIT_", "COV_CORE_", "COVERAGE_", "PYTEST_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    git("init", "-q")
    shutil.copy(ROOT / "pyproject.toml", tmp_path)
    SOURCE.mkdir(parents=True)
    (SOURCE / "__init__.py").write_text("value = 1\n")
    Path(".gitignore").write_text(".cache/\n__pycache__/\nsummary.md\n")
    Path("tests").mkdir()
    Path("tests/test_demo.py").write_text(
        "from src.sql_generator import value\n\ndef test_ok():\n    assert value == 1\n"
    )
    return SOURCE / "有 空白.py"


def run_report(*args):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts/coverage_report.py"), *args],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_modified_rename_pure_rename_and_deletions(project):
    project.write_text("a = 0\nb = 1\nc = 2\nd = 3\ne = 4\n")
    base = snapshot()
    new = project.rename(SOURCE / "新 檔案.py")
    new.write_text("a = 0\nb = 7\nc = 2\nd = 3\ne = 4\nf = 5\ng = 6\n")
    head = snapshot()
    assert changed_lines(base, head) == {new.as_posix(): {2, 6, 7}}
    new.rename(project)
    renamed = snapshot()
    assert changed_lines(head, renamed) == {project.as_posix(): set()}
    project.write_text("a = 0\nc = 2\nd = 3\ne = 4\nf = 5\ng = 6\n")
    assert changed_lines(renamed, snapshot()) == {project.as_posix(): set()}
    project.unlink()
    assert changed_lines(head, snapshot()) == {}


def test_unimported_module_is_zero_and_no_executable_changes_are_na(project):
    base = snapshot()
    project.write_text("x = 1\n# comment\ny = 2\n")
    head = snapshot()
    result = run_report("--base", base)
    assert result.returncode == 0, result.stdout + result.stderr
    summary = Path("summary.md").read_text()
    assert head in summary and base in summary
    assert "Project lines | 1/3 | 33.33%" in summary
    assert "Diff lines | 0/2 | 0.00%" in summary
    assert "有 空白.py'  lines: 1, 3" in summary
    report = next(Path(".cache/coverage").glob("*/coverage.json"))
    assert json.loads(report.read_text())["files"][project.as_posix()]["missing_lines"] == [1, 3]

    project.write_text("x = 1\n# new comment\ny = 2\n")
    Path("README.md").write_text("docs")
    snapshot()
    result = run_report("--base", head)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Diff lines | 0/0 | N/A" in result.stdout
    assert len(list(Path(".cache/coverage").glob("*/summary.md"))) == 2


def test_subprocess_lines_count_even_when_the_child_changes_directory(project):
    base = snapshot()
    project.write_text("print('generated')\n")
    Path("tests/test_child.py").write_text(
        """import subprocess
import sys
from pathlib import Path

def test_child(tmp_path):
    script = Path("src/sql_generator/有 空白.py").resolve()
    child = subprocess.run([sys.executable, str(script)], cwd=tmp_path,
                           capture_output=True, text=True, check=True)
    assert child.stdout.strip() == "generated" and not child.stderr
    assert not list(tmp_path.iterdir())
"""
    )
    snapshot()
    result = run_report("--base", base)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Diff lines | 1/1 | 100.00%" in result.stdout
    report = next(Path(".cache/coverage").glob("*/coverage.json"))
    assert json.loads(report.read_text())["files"][project.as_posix()]["executed_lines"] == [1]


@pytest.mark.parametrize("args", [(), ("--gate",)])
def test_invalid_base_and_failing_tests_do_not_report_success(project, args):
    project.write_text("x = 1\n")
    snapshot()
    assert run_report(*args, "--base", "absent-ref").returncode != 0
    Path("tests/test_demo.py").write_text("def test_bad():\n    assert False\n")
    result = run_report(*args)
    assert result.returncode == 1
    assert "1 failed" in result.stdout
    assert not Path("summary.md").exists()


def test_both_gates_fail_after_writing_all_summaries(project):
    base = snapshot()
    project.write_text("x = 1\n# comment\ny = 2\n")
    snapshot()
    result = run_report("--gate", "--base", base)
    assert result.returncode == 1, result.stdout + result.stderr
    summary = Path("summary.md").read_text()
    (local,) = Path(".cache/coverage").glob("*/summary.md")
    assert local.read_text() == summary and summary in result.stdout
    assert "## Test coverage — Failed" in summary
    assert "Project lines | 1/3 | 33.33% | 100% | Failed" in summary
    assert "Diff lines | 0/2 | 0.00% | 90% | Failed" in summary
    assert "### Missing diff lines\n\n    'src/sql_generator/有 空白.py'  lines: 1, 3" in summary


def test_empty_diff_still_checks_project_and_can_recover(project):
    project.write_text("x = 1\n")
    base = snapshot()
    project.write_text("x = 1\n# comment\n")
    snapshot()
    result = run_report("--gate", "--base", base)
    assert result.returncode == 1
    assert "Project lines | 1/2 | 50.00% | 100% | Failed" in result.stdout
    assert "Diff lines | 0/0 | N/A | 90% | N/A" in result.stdout

    Path("tests/test_module.py").write_text(
        "import runpy\n\ndef test_module():\n"
        "    assert runpy.run_path('src/sql_generator/有 空白.py')['x'] == 1\n"
    )
    snapshot()
    result = run_report("--gate", "--base", base)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "## Test coverage — Passed" in result.stdout
    assert "Project lines | 2/2 | 100.00% | 100% | Passed" in result.stdout
    assert "Diff lines | 0/0 | N/A | 90% | N/A" in result.stdout


@pytest.mark.parametrize(
    ("floor", "hits", "project_result", "diff_result", "status"),
    [
        (80, 9, "Passed", "Passed", 0),
        (80, 8, "Passed", "Failed", 1),
        (100, 9, "Failed", "Passed", 1),
    ],
)
def test_diff_gate_independent_of_project(
    project, floor, hits, project_result, diff_result, status
):
    # Only this disposable project uses a lower floor to isolate the diff gate.
    config = Path("pyproject.toml")
    config.write_text(
        config.read_text().replace("project-line-min = 100", f"project-line-min = {floor}")
    )
    base = snapshot()
    # The condition runs, but the body does not. Exactly ten lines are executable.
    project.write_text(
        "if __name__ == '__main__':\n"
        + "    skipped = True\n" * (10 - hits)
        + "value = 1\n" * (hits - 1)
    )
    Path("tests/test_module.py").write_text(
        "import runpy\n\ndef test_module():\n"
        "    assert runpy.run_path('src/sql_generator/有 空白.py')['value'] == 1\n"
    )
    snapshot()
    result = run_report("--gate", "--base", base)
    assert result.returncode == status, result.stdout + result.stderr
    project_row = next(line for line in result.stdout.splitlines() if "| Project lines |" in line)
    assert f"{hits + 1}/11" in project_row and project_row.endswith(
        f"| {floor}% | {project_result} |"
    )
    assert f"Diff lines | {hits}/10 | {hits * 10}.00% | 90% | {diff_result}" in result.stdout


def test_push_enforces_project_without_diff(project):
    project.write_text("x = 1\n")
    snapshot()
    result = run_report("--gate")
    assert result.returncode == 1
    assert "Project lines | 1/2 | 50.00% | 100% | Failed" in result.stdout
    assert "Diff lines" not in result.stdout


def test_gate_rejects_missing_config_and_dirty_source(project):
    base = snapshot()
    project.write_text("x = 1\n")
    result = run_report("--gate", "--base", base)
    assert result.returncode != 0 and "requires a clean" in result.stderr

    config = Path("pyproject.toml")
    config.write_text(
        config.read_text().replace("[tool.sql-generator.coverage-gate]", "[tool.other]")
    )
    result = run_report("--gate")
    assert result.returncode != 0 and "Missing [tool.sql-generator.coverage-gate]" in result.stderr
    assert not Path("summary.md").exists()
