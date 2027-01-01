"""Check line-only reporting independently of coverage.py's combined score."""

from pathlib import Path

import pytest

from scripts import coverage_report as report


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    report.SOURCE.mkdir(parents=True)
    module = report.SOURCE / "model.py"
    module.touch()
    return {
        "meta": {"branch_coverage": True, "version": "7"},
        "totals": {
            "num_statements": 3,
            "covered_lines": 2,
            "num_branches": 2,
            "covered_branches": 1,
            "percent_covered": 60,
        },
        "files": {
            module.as_posix(): {
                "summary": {"covered_lines": 2, "num_statements": 3},
                "executed_lines": [1, 2],
                "missing_lines": [5],
                "missing_branches": [[1, -1]],
            }
        },
    }


def test_project_lines_are_separate_from_branches(sample):
    text, failed = report.render(sample, "abc", None)
    assert not failed and "Threshold" not in text
    assert "Project lines | 2/3 | 66.67%" in text
    assert "Branches | 1/2 | 50.00%" in text
    assert "lines: 5  branches: 1->exit" in text
    assert "Diff lines" not in text and "60.00%" not in text


def test_diff_counts_only_executable_changed_lines(sample, monkeypatch):
    def changes(base, head):
        assert (base, head) == ("base", "head")
        return {"src/sql_generator/model.py": {2, 3, 4, 5}}

    monkeypatch.setattr(report, "changed_lines", changes)
    text, failed = report.render(sample, "head", "base")
    assert not failed
    assert "Diff lines | 1/2 | 50.00%" in text
    assert "Missing diff lines\n\n    'src/sql_generator/model.py'  lines: 5" in text


def test_unmapped_file_cannot_silently_disappear(sample):
    (report.SOURCE / "other.py").touch()
    with pytest.raises(ValueError, match="other.py"):
        report.render(sample, "head", "base")


def test_empty_project_is_not_an_empty_diff(sample):
    sample["totals"]["num_statements"] = 0
    with pytest.raises(ValueError, match="executable project lines"):
        report.render(sample, "head", "base")


@pytest.mark.parametrize("missing", [[], [2]])
def test_inconsistent_line_details_cannot_be_na(sample, missing):
    sample["files"]["src/sql_generator/model.py"]["missing_lines"] = missing
    with pytest.raises(ValueError, match="Inconsistent line data"):
        report.render(sample, "head", "base")


@pytest.mark.parametrize("lines", [["5"], [0], [5, 5]])
def test_corrupted_line_numbers_cannot_turn_a_failed_diff_into_na(sample, lines):
    sample["files"]["src/sql_generator/model.py"]["missing_lines"] = lines
    with pytest.raises(ValueError, match="Invalid missing_lines|Inconsistent line data"):
        report.render(sample, "head", "base", report.Thresholds(project=100, diff=90))


def test_inconsistent_project_totals_are_rejected(sample):
    sample["totals"]["covered_lines"] = 1
    with pytest.raises(ValueError, match="Inconsistent project totals"):
        report.render(sample, "head", None)


@pytest.mark.parametrize(
    ("covered", "total", "minimum", "rate", "failed"),
    [
        (500, 500, 100, "100.00%", False),
        (499, 500, 100, "99.80%", True),
        (9, 10, 90, "90.00%", False),
        (8, 9, 90, "88.89%", True),
        (8, 10, 90, "80.00%", True),
        (26_999, 30_000, 90, "90.00%", True),
        (29_999, 30_000, 100, "100.00%", True),
    ],
)
def test_line_gate_uses_exact_counts(covered, total, minimum, rate, failed):
    metric = report.Metric("Lines", covered, total, minimum)
    assert metric.failed is failed
    result = "Failed" if failed else "Passed"
    assert (
        metric.row(gate=True) == f"| Lines | {covered}/{total} | {rate} | {minimum}% | {result} |"
    )


def test_low_branch_coverage_is_report_only(sample):
    text, failed = report.render(sample, "head", None, report.Thresholds(project=66, diff=90))
    assert not failed
    assert "Project lines | 2/3 | 66.67% | 66% | Passed" in text
    assert "Branches | 1/2 | 50.00% | — | Report" in text
    assert "Diff lines" not in text


@pytest.mark.parametrize(
    "settings",
    [
        "",
        "project-line-min = 100",
        "diff-line-min = 90",
        "project-line-min = true\ndiff-line-min = 90",
        "project-line-min = 100\ndiff-line-min = 90.0",
        "project-line-min = -1\ndiff-line-min = 90",
        "project-line-min = 100\ndiff-line-min = 101",
    ],
)
def test_invalid_thresholds_are_not_silently_disabled(tmp_path, settings):
    config = tmp_path / "pyproject.toml"
    config.write_text(f"[tool.sql-generator.coverage-gate]\n{settings}\n")
    with pytest.raises(ValueError, match="line-min"):
        report.read_thresholds(config)


def test_fixed_thresholds_match_post_merge_baseline():
    config = Path(__file__).resolve().parents[2] / "pyproject.toml"
    assert report.read_thresholds(config) == report.Thresholds(project=100, diff=90)
