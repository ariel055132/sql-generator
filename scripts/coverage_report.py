"""Run pytest once, report coverage and optionally enforce line coverage gates."""

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

SOURCE = Path("src/sql_generator")


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


def commit(ref: str) -> str:
    return git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()


def changed_lines(base: str, head: str) -> dict[str, set[int] | None]:
    """Map new paths to new-side hunk lines. None means a wholly new Python file."""
    names = git(
        "diff",
        "--name-status",
        "-z",
        "--find-renames",
        "--diff-filter=AMRT",
        base,
        head,
        "--",
        str(SOURCE),
    )
    changes = {}
    fields = iter(names.split(b"\0")[:-1])
    for status in fields:
        old = os.fsdecode(next(fields))
        new = os.fsdecode(next(fields)) if status.startswith(b"R") else old
        if not new.endswith(".py"):
            continue
        if status in (b"A", b"T") or not old.endswith(".py"):
            changes[new] = None
            continue

        # Compare blobs so quoted paths, spaces and renames never enter the hunk parser.
        patch = git(
            "diff",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--text",
            "--unified=0",
            "--inter-hunk-context=0",
            f"{base}:{old}",
            f"{head}:{new}",
        )
        lines = set()
        for start, length in re.findall(rb"^@@ -[0-9,]+ \+(\d+)(?:,(\d+))? @@", patch, re.M):
            first = int(start)
            lines.update(range(first, first + int(length or 1)))
        changes[new] = lines
    return changes


@dataclass(frozen=True)
class Thresholds:
    project: int
    diff: int


def read_thresholds(path: Path) -> Thresholds:
    with path.open("rb") as stream:
        config = tomllib.load(stream)
    try:
        settings = config["tool"]["sql-generator"]["coverage-gate"]
    except (KeyError, TypeError) as exc:
        raise ValueError("Missing [tool.sql-generator.coverage-gate]") from exc

    def minimum(key: str) -> int:
        value = settings.get(key) if isinstance(settings, dict) else None
        if type(value) is not int or not 0 <= value <= 100:
            raise ValueError(f"{key} must be an integer from 0 to 100")
        return value

    return Thresholds(minimum("project-line-min"), minimum("diff-line-min"))


@dataclass(frozen=True)
class Metric:
    name: str
    covered: int
    total: int
    minimum: int | None = None

    def __post_init__(self) -> None:
        if (
            type(self.covered) is not int
            or type(self.total) is not int
            or not 0 <= self.covered <= self.total
        ):
            raise ValueError(f"Invalid {self.name} counts: {self.covered}/{self.total}")

    @property
    def failed(self) -> bool:
        # Only the displayed percentage is rounded. A valid empty diff is N/A.
        return self.minimum is not None and self.covered * 100 < self.minimum * self.total

    def row(self, *, gate: bool) -> str:
        rate = f"{self.covered / self.total:.2%}" if self.total else "N/A"
        row = f"| {self.name} | {self.covered}/{self.total} | {rate} |"
        if not gate:
            return row
        if self.minimum is None:
            return f"{row} — | Report |"
        result = "Failed" if self.failed else "Passed"
        return f"{row} {self.minimum}% | {result if self.total else 'N/A'} |"


def validate_report(data: dict) -> None:
    """Missing line data must never turn a measurable diff into N/A."""
    totals = data["totals"]
    files = data["files"]
    if data["meta"]["branch_coverage"] is not True or not totals["num_statements"]:
        raise ValueError("Expected branch data and executable project lines")
    expected = {path.as_posix() for path in SOURCE.rglob("*.py")}
    if not expected or expected != files.keys():
        raise ValueError(f"Coverage file mismatch: {sorted(expected ^ files.keys())}")

    hits = statements = 0
    for name, info in files.items():
        for key in ("executed_lines", "missing_lines"):
            lines = info[key]
            if not isinstance(lines, list) or any(type(n) is not int or n < 1 for n in lines):
                raise ValueError(f"Invalid {key}: {name}")
        covered = set(info["executed_lines"])
        missing = set(info["missing_lines"])
        summary = info["summary"]
        if (
            covered & missing
            or len(covered) != len(info["executed_lines"])
            or len(missing) != len(info["missing_lines"])
            or len(covered) != summary["covered_lines"]
            or len(covered) + len(missing) != summary["num_statements"]
        ):
            raise ValueError(f"Inconsistent line data: {name}")
        hits += len(covered)
        statements += len(covered) + len(missing)
    if (hits, statements) != (totals["covered_lines"], totals["num_statements"]):
        raise ValueError("Inconsistent project totals")


def render(
    data: dict, head: str, base: str | None, thresholds: Thresholds | None = None
) -> tuple[str, bool]:
    """Return the full report and whether any line gate failed."""
    validate_report(data)
    totals = data["totals"]
    files = data["files"]
    changes = changed_lines(base, head) if base else {}
    if changes.keys() - files.keys():
        raise ValueError(f"Unmapped changes: {sorted(changes.keys() - files.keys())}")

    hits = missed = 0
    diff_details = []
    details = []
    for name, info in sorted(files.items()):
        covered = set(info["executed_lines"])
        missing = set(info["missing_lines"])
        if name in changes:
            changed = changes[name]
            if changed is None:
                changed = covered | missing
            hits += len(covered & changed)
            uncovered = sorted(missing & changed)
            missed += len(uncovered)
            if uncovered:
                diff_details.append(f"    {name!r}  lines: {', '.join(map(str, uncovered))}")
        branches = [f"{a}->{b if b > 0 else 'exit'}" for a, b in info["missing_branches"]]
        if missing or branches:
            lines = ", ".join(map(str, sorted(missing))) or "-"
            details.append(f"    {name!r}  lines: {lines}  branches: {', '.join(branches) or '-'}")

    metrics = [
        Metric(
            "Project lines",
            totals["covered_lines"],
            totals["num_statements"],
            thresholds.project if thresholds else None,
        ),
    ]
    if base:
        metrics.append(
            Metric("Diff lines", hits, hits + missed, thresholds.diff if thresholds else None)
        )
    metrics.append(Metric("Branches", totals["covered_branches"], totals["num_branches"]))

    failed = any(metric.failed for metric in metrics)
    title = "## Test coverage"
    if thresholds:
        title += " — Failed" if failed else " — Passed"
    rows = [
        title,
        "",
        f"HEAD `{head}` · Python {platform.python_version()} · coverage.py {data['meta']['version']}",
    ]
    if base:
        rows.append(f"Diff base `{base}`")
    header = "| Metric | Covered / total | Coverage |"
    separator = "| --- | ---: | ---: |"
    if thresholds:
        header += " Threshold | Result |"
        separator += " ---: | --- |"
    rows.extend(["", header, separator])
    rows.extend(metric.row(gate=thresholds is not None) for metric in metrics)
    if diff_details:
        rows.extend(["", "### Missing diff lines", "", *diff_details])
    rows.extend(["", "### Missing lines and branches", "", *(details or ["None"])])
    return "\n".join(rows) + "\n", failed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="Compare a committed base ref to the checked-out HEAD")
    parser.add_argument(
        "--gate",
        action="store_true",
        help="Enforce project line coverage and, with --base, diff line coverage from pyproject.toml",
    )
    args = parser.parse_args()
    head = commit("HEAD")
    base = commit(args.base) if args.base is not None else None
    if base and git("status", "--porcelain", "--", str(SOURCE)):
        raise ValueError("Diff coverage requires a clean src/sql_generator tree")

    root = Path.cwd()
    config = root / "pyproject.toml"
    thresholds = read_thresholds(config) if args.gate else None
    cache = root / ".cache/coverage"
    cache.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(dir=cache))
    report = run / "coverage.json"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--cov",
            f"--cov-config={config}",
            f"--cov-report=json:{report}",
        ],
        env={**os.environ, "COVERAGE_FILE": str(run / ".coverage")},
        check=False,
    )
    if result.returncode:
        return result.returncode

    summary, failed = render(json.loads(report.read_text(encoding="utf-8")), head, base, thresholds)
    print(summary)
    (run / "summary.md").write_text(summary, encoding="utf-8")
    if target := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(target).open("a", encoding="utf-8") as stream:
            stream.write(summary)
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"Cannot report coverage: {exc}")
