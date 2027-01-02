"""Guard local Claude review delivery. Codex supplies fresh GitHub data and posts replies."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = "ariel055132/sql-generator"
BOT = "github-actions[bot]"
MARKER = "<!-- sql-generator:claude-initial:v1 -->"
URL = f"https://github.com/{REPO}"
REMOTES = {URL, URL + ".git", f"git@github.com:{REPO}.git"}
REQUIRED = {"Ruff", "pytest (Python 3.12)", "pytest (Python 3.13)"}


class Stop(Exception):
    """Reconcile live state before another attempt."""


def require(condition, message):
    if not condition:
        raise Stop(message)


def git_failure(command, result):
    # Only emit fixed labels. Hook and remote output may contain credentials or private data.
    message = f"git {command} failed (exit {result.returncode})."
    if command in ("commit", "push"):
        output = (result.stdout + "\n" + result.stderr).lower()
        for hook in ("Ruff lint", "Ruff format"):
            if re.search(rf"{hook.lower()}[^\n]*failed", output):
                message += f" {hook} failed."
        for cause in (
            "files were modified by this hook",
            "authentication failed",
            "permission denied",
            "could not read username",
            "non-fast-forward",
            "remote rejected",
            "pre-receive hook declined",
            "failed to sign",
        ):
            if cause in output:
                message += f" {cause}."
    return message + " Inspect local and remote state."


def git(*args):
    result = subprocess.run(["git", *args], text=True, capture_output=True, timeout=90)
    if result.returncode:
        raise Stop(git_failure(args[0], result))
    return result.stdout.rstrip("\n")


def check_pr(data):
    target, pr = data["target"], data["pr"]
    require(
        all(type(target[key]) is int and target[key] > 0 for key in ("number", "review_id")),
        "Invalid PR or review ID.",
    )
    require(
        data["permission"] in ("admin", "maintain", "write")
        and data["viewer"]
        and data["viewer"] == target["viewer"],
        "Unexpected account or no write access.",
    )
    require(
        pr["state"] == "open"
        and pr["draft"] is False
        and pr["merged"] is False
        and pr["number"] == target["number"]
        and pr["url"] == f"{URL}/pull/{target['number']}"
        and pr["head_repo_full_name"] == REPO
        and pr["head"] == target["branch"]
        and pr["head"] != "main"
        and pr["base"] == "main"
        and pr["base_sha"] == target["base"],
        "Wrong PR, branch or base.",
    )
    for key in ("base", "reviewed", "tree"):
        require(re.fullmatch("[0-9a-f]{40}", target[key]), "Invalid Git object ID.")
    ids = target["roots"]
    require(
        ids and len(ids) == len(set(ids)) and all(type(i) is int and i > 0 for i in ids),
        "Select distinct root comment IDs.",
    )
    summary = [
        c
        for c in data["comments"]
        if c["id"] == target["review_id"]
        and c.get("review") == "COMMENTED"
        and c["user"]["login"] == BOT
        and MARKER in c["body"]
        and f"<!-- head:{target['reviewed']} -->" in c["body"]
    ]
    require(len(summary) == 1, "Cannot verify the Claude review.")


def confirmed_reply(data, thread, root, marker):
    """The comments and thread queries can see different states after a write."""
    viewer = data["viewer"]
    replies = [c for c in data["comments"] if c["user"]["login"] == viewer and marker in c["body"]]
    inline = [
        c for c in thread["comments"][1:] if c["author"]["login"] == viewer and marker in c["body"]
    ]
    if not replies and not inline:
        return False
    require(
        len(replies) == len(inline) == 1
        and replies[0]["id"] == inline[0]["database_id"]
        and replies[0].get("in_reply_to_id") == root
        and replies[0]["body"] == inline[0]["body"],
        "Ambiguous reply. Refresh both GitHub queries before continuing.",
    )
    return True


def pending_replies(data, fix=None):
    target = data["target"]
    pending = []
    for root in target["roots"]:
        original = [
            c
            for c in data["comments"]
            if c["id"] == root
            and c.get("pull_request_review_id") == target["review_id"]
            and c.get("in_reply_to_id") is None
            and c["user"]["login"] == BOT
        ]
        threads = [
            t for t in data["threads"] if t["comments"] and t["comments"][0]["database_id"] == root
        ]
        require(len(original) == len(threads) == 1, "Missing or ambiguous root comment.")
        thread, comment = threads[0], original[0]
        require(
            thread["comments"][0]["body"] == comment["body"] and thread["path"] == comment["path"],
            "Thread mismatch.",
        )
        require(thread["head_sha"] == (fix or target["reviewed"]), "Stale thread snapshot.")
        if fix is None:
            require(
                thread["is_outdated"] is False
                and thread["line"] == comment["line"]
                and thread["diff_side"] == comment["side"],
                "Review no longer targets this change.",
            )
        # After a fix GitHub can mark the original thread outdated and clear its line.
        marker = f"<!-- codex-fix:v1:{target['number']}:{target['review_id']}:{root}:{fix} -->"
        if fix and confirmed_reply(data, thread, root, marker):
            continue
        require(thread["is_resolved"] is False, "Thread already resolved.")
        pending.append({"comment_id": root, "marker": marker})
    return pending


def check_checkout(target):
    branch = target["branch"]
    require(not git("rev-parse", "--show-prefix"), "Run from the repository root.")
    require(git("branch", "--show-current") == branch and branch, "Not on the PR branch.")
    git("check-ref-format", "refs/heads/" + branch)
    for flags in ((), ("--push",)):
        require(
            git("remote", "get-url", *flags, "--all", "origin") in REMOTES, "Unexpected origin."
        )
    for name in (
        "MERGE_HEAD",
        "CHERRY_PICK_HEAD",
        "REVERT_HEAD",
        "rebase-apply",
        "rebase-merge",
        "sequencer",
    ):
        require(
            not Path(git("rev-parse", "--git-path", name)).exists(), "Git operation in progress."
        )
    git("diff", "--quiet", "--")
    require(not git("ls-files", "--others", "--exclude-standard"), "Unexpected untracked files.")
    require(git("write-tree") == target["tree"], "Staged changes differ from the tested tree.")
    return git("rev-parse", "HEAD")


def check_fix(target, fix):
    require(
        git("show", "-s", "--no-show-signature", "--format=%P %T", fix)
        == f"{target['reviewed']} {target['tree']}",
        "Expected a single fix based on the reviewed commit.",
    )


def check_remote(branch, expected):
    ref = f"refs/heads/{branch}"
    require(
        git("ls-remote", "--refs", "origin", ref) == f"{expected}\t{ref}", "Remote branch moved."
    )


def deliver(data, commit=None, push=False):
    """One mutation per call. Resume from the local commit and GitHub's current head."""
    check_pr(data)
    target = data["target"]
    reviewed, branch = target["reviewed"], target["branch"]
    remote = data["pr"]["head_sha"]
    local = check_checkout(target)
    require(remote in (reviewed, local), "PR head changed.")
    require(git("rev-parse", reviewed + "^{tree}") != target["tree"], "No fix staged.")
    if local == reviewed:
        pending_replies(data)
        if not commit:
            return {"next": "commit"}
        require(
            commit.strip() and "\n" not in commit and "\r" not in commit, "Use a single subject."
        )
        check_remote(branch, reviewed)
        git("commit", "-m", commit)
        local = check_checkout(target)
        check_fix(target, local)
        return {"next": "push", "fix": local}
    check_fix(target, local)
    if remote == reviewed:
        pending_replies(data)
        if not push:
            return {"next": "push", "fix": local}
        check_remote(branch, reviewed)
        git(
            "push",
            "--no-follow-tags",
            "--recurse-submodules=no",
            "origin",
            f"{local}:refs/heads/{branch}",
        )
        check_remote(branch, local)
        return {"next": "refresh", "fix": local}

    pending = pending_replies(data, local)
    ci = data.get("ci")
    if not ci or ci.get("status") != "completed":
        return {"next": "wait", "fix": local}
    jobs = [j for j in ci["jobs"] if j["name"] in REQUIRED]
    require(
        ci["sha"] == local
        and ci["event"] == "pull_request"
        and ci["name"] == "CI"
        and ci["conclusion"] == "success"
        and type(ci["id"]) is int
        and ci["id"] > 0
        and sorted(j["name"] for j in jobs) == sorted(REQUIRED)
        and all(
            j["run_id"] == ci["id"] and j["status"] == "completed" and j["conclusion"] == "success"
            for j in jobs
        ),
        "No successful PR CI for this fix.",
    )
    if not pending:
        return {"next": "done", "fix": local, "ci": ci["id"]}
    return {"next": "reply", "fix": local, "ci": ci["id"], "pending": pending}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--commit", metavar="SUBJECT")
    flags.add_argument("--push", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(deliver(json.load(sys.stdin), args.commit, args.push)))
    except Stop as exc:
        raise SystemExit(str(exc)) from None
    except (
        KeyError,
        IndexError,
        ValueError,
        TypeError,
        AttributeError,
        OSError,
        subprocess.SubprocessError,
    ):
        raise SystemExit(
            "Invalid input or interrupted operation. Recheck Git and GitHub."
        ) from None
