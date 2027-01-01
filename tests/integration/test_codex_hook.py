"""Replay Codex CLI apply_patch results in a temporary project with real Ruff."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "sample project"
    (root / ".codex").mkdir(parents=True)
    shutil.copy(PROJECT / ".codex/ruff_after_edit.py", root / ".codex")
    shutil.copy(PROJECT / "pyproject.toml", root)
    return root


def call_hook(root, changes, *, cwd=None, tool="apply_patch", code=0):
    event = {
        "hook_event_name": "PostToolUse",
        "tool_name": tool,
        "cwd": str(cwd or root),
        "tool_response": (
            f"Exit code: {code}\nWall time: 0 seconds\nOutput:\n"
            f"Success. Updated the following files:\n{changes}\n"
        ),
    }
    result = subprocess.run(
        [sys.executable, "-I", str(root / ".codex/ruff_after_edit.py")],
        cwd=cwd or root,
        input=json.dumps(event),
        text=True,
        capture_output=True,
        timeout=15,
        check=True,
    )
    assert not result.stderr
    return json.loads(result.stdout) if result.stdout else None


def test_formats_changed_files_and_reports_lint_without_deleting_imports(project):
    binary = "Scripts/ruff.exe" if os.name == "nt" else "bin/ruff"
    ruff = project / ".venv" / binary
    ruff.parent.mkdir(parents=True)
    ruff.symlink_to(Path(sys.executable).with_name(ruff.name))
    src = project / "src"
    src.mkdir()
    edited = src / "with space.py"
    edited.write_text("import os\nvalue=  1\n")
    added = src / "new.py"
    added.write_text("result= missing\n")
    other = src / "other.py"
    other.write_text("unrelated=  2\n")

    response = call_hook(project, "M with space.py\nA new.py", cwd=src)
    assert edited.read_text() == "import os\n\nvalue = 1\n"
    assert added.read_text() == "result = missing\n"
    assert other.read_text() == "unrelated=  2\n"
    details = response["hookSpecificOutput"]
    assert details["hookEventName"] == "PostToolUse"
    assert "F401" in details["additionalContext"] and "F821" in details["additionalContext"]

    added.write_text("result= 3\n")
    success = call_hook(project, f"M {added}")
    assert added.read_text() == "result = 3\n" and "systemMessage" not in success


def test_skips_failed_patches_deletes_non_python_and_other_tools(project):
    path = project / "keep.py"
    path.write_text("keep=  1\n")
    assert call_hook(project, "M keep.py", code=1) is None
    assert call_hook(project, "M keep.py", tool="Bash") is None
    assert call_hook(project, "D keep.py\nM README.md") is None
    assert path.read_text() == "keep=  1\n"


def test_ignores_external_paths_links_and_business_data(project):
    outside = project.parent / "outside.py"
    outside.write_text("value=  1\n")
    (project / "link.py").symlink_to(outside)
    (project / "hard.py").hardlink_to(outside)
    (project / "input").mkdir()
    (project / "input/data.py").write_text("data=  1\n")
    edits = "M ../outside.py\nA link.py\nA hard.py\nM input/data.py"
    assert call_hook(project, edits) is None
    assert outside.read_text() == "value=  1\n"


def test_missing_project_ruff_reports_setup_without_using_global_ruff(project):
    path = project / "new.py"
    path.write_text("value=  1\n")
    response = call_hook(project, "A new.py")
    assert "uv sync --locked" in response["hookSpecificOutput"]["additionalContext"]
    assert path.read_text() == "value=  1\n"
