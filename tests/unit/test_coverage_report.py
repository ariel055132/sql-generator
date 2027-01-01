"""Check line-only reporting independently of coverage.py's combined score."""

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
    text = report.render(sample, "abc", None)
    assert "Project lines | 2/3 | 66.67%" in text
    assert "Branches | 1/2 | 50.00%" in text
    assert "lines: 5  branches: 1->exit" in text
    assert "Diff lines" not in text and "60.00%" not in text


def test_diff_counts_only_executable_changed_lines(sample, monkeypatch):
    def changes(base, head):
        assert (base, head) == ("base", "head")
        return {"src/sql_generator/model.py": {2, 3, 4, 5}}

    monkeypatch.setattr(report, "changed_lines", changes)
    text = report.render(sample, "head", "base")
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


def test_inconsistent_project_totals_are_rejected(sample):
    sample["totals"]["covered_lines"] = 1
    with pytest.raises(ValueError, match="Inconsistent project totals"):
        report.render(sample, "head", None)
