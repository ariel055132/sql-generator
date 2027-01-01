"""Format and lint only files reported by a successful Codex patch."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUFF = ROOT / ".venv" / ("Scripts/ruff.exe" if os.name == "nt" else "bin/ruff")


def edited_files(event):
    if event.get("hook_event_name") != "PostToolUse" or event.get("tool_name") != "apply_patch":
        return []
    # Codex lists moves under the destination path. Ignore deletes and failed patches.
    response = event.get("tool_response")
    if not isinstance(response, str) or not response.startswith("Exit code: 0\n"):
        return []

    cwd = Path(event["cwd"]).resolve()
    if not cwd.is_relative_to(ROOT):
        return []

    files = []
    for line in response.splitlines():
        if not line.startswith(("A ", "M ")):
            continue
        path = cwd / line[2:]
        if path.suffix not in {".py", ".pyi"}:
            continue
        # Never follow a symlink, or rewrite a file shared through a hard link.
        absolute = Path(os.path.abspath(path))
        if not absolute.is_relative_to(ROOT) or path.resolve() != absolute:
            continue
        relative = absolute.relative_to(ROOT)
        if relative.parts[0] in {".git", ".venv", ".cache", ".codex", "input", "output"}:
            continue
        if absolute.is_file() and absolute.stat().st_nlink == 1:
            files.append(str(relative))
    return files


def run_ruff(files):
    messages = []
    failed = False
    # Incomplete edits may still need imports that look unused. Leave fixes to pre-commit.
    for args in (["format"], ["check", "--no-fix", "--output-format=concise"]):
        result = subprocess.run(
            [RUFF, *args, "--no-cache", "--force-exclude", "--", *files],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        failed |= result.returncode != 0
        messages.append((result.stdout + result.stderr).strip())
    if "reformatted" in messages[0]:
        messages.insert(0, "Ruff changed the layout. Re-read these files before editing again.")
    return failed, "\n".join(messages)


def main():
    try:
        files = edited_files(json.load(sys.stdin))
        if not files:
            return
        failed, details = run_ruff(files)
    except FileNotFoundError as exc:
        failed = True
        details = (
            "Ruff unavailable. Run uv sync --locked --no-python-downloads."
            if not RUFF.exists()
            else str(exc)
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        failed, details = True, str(exc)

    output = {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": f"Ruff after edit:\n{details[:3000]}",
        }
    }
    if failed:
        output["systemMessage"] = "Ruff 檢查未通過，請查看診斷訊息。"
    print(json.dumps(output))


if __name__ == "__main__":
    main()
