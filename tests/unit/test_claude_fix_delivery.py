"""Exercise delivery offline with a local bare remote and GitHub-shaped records."""

from copy import deepcopy
from pathlib import Path

import pytest

from scripts import claude_fix_delivery as delivery
from scripts import claude_review as review

BRANCH = "codex/fix-example"
BASE = "b" * 40
HEAD = "a" * 40
FIX = "c" * 40


@pytest.fixture
def data():
    bot = {"login": review.BOT}
    root = {
        "id": 12,
        "user": bot,
        "pull_request_review_id": 11,
        "path": "service.py",
        "line": 1,
        "side": "RIGHT",
        "body": "Finding",
    }
    return {
        "target": {
            "number": 9,
            "branch": BRANCH,
            "base": BASE,
            "reviewed": HEAD,
            "tree": "f" * 40,
            "review_id": 11,
            "roots": [12],
            "viewer": "maintainer",
        },
        "viewer": "maintainer",
        "permission": "write",
        "pr": {
            "number": 9,
            "url": f"https://github.com/{review.REPO}/pull/9",
            "state": "open",
            "merged": False,
            "draft": False,
            "base": "main",
            "base_sha": BASE,
            "head_repo_full_name": review.REPO,
            "head": BRANCH,
            "head_sha": HEAD,
        },
        "comments": [
            {
                "id": 11,
                "user": bot,
                "review": "COMMENTED",
                "body": f"{review.MARKER}\n<!-- head:{HEAD} -->",
            },
            root,
        ],
        "threads": [
            {
                "is_resolved": False,
                "is_outdated": False,
                "head_sha": HEAD,
                "path": "service.py",
                "line": 1,
                "diff_side": "RIGHT",
                "comments": [{"database_id": 12, "body": "Finding"}],
            }
        ],
    }


@pytest.mark.parametrize(
    "change",
    [
        {"number": 10},
        {"state": "closed"},
        {"draft": True},
        {"merged": True},
        {"url": "https://example.org/pull/9"},
        {"head_repo_full_name": "other/fork"},
        {"head": "other"},
        {"base": "other"},
        {"base_sha": HEAD},
    ],
)
def test_wrong_pr(data, change):
    data["pr"].update(change)
    with pytest.raises(delivery.Stop, match="Wrong PR"):
        delivery.check_pr(data)


@pytest.mark.parametrize(
    "key, change",
    [
        ("permission", "read"),
        ("viewer", "other"),
        ("target", {"roots": []}),
        ("target", {"roots": [12, 12]}),
        ("target", {"tree": "bad"}),
        ("target", {"reviewed": BASE}),
        ("target", {"review_id": 13}),
        ("target", {"number": 0}),
        ("target", {"review_id": True}),
        ("summary", {"user": {"login": "other"}}),
        ("summary", {"body": f"<!-- head:{HEAD} -->"}),
        ("root", {"pull_request_review_id": 13}),
        ("root", {"in_reply_to_id": 10}),
        ("root", {"user": {"login": "other"}}),
        ("thread", {"path": "other.py"}),
        ("thread", {"line": 2}),
        ("thread", {"head_sha": BASE}),
        ("thread", {"is_outdated": True}),
        ("thread", {"is_resolved": True}),
        ("thread", {"comments": []}),
    ],
)
def test_rejects_changed_context(data, key, change):
    if key in {"permission", "viewer"}:
        data[key] = change
    else:
        records = {
            "target": data["target"],
            "summary": data["comments"][0],
            "root": data["comments"][1],
            "thread": data["threads"][0],
        }
        records[key].update(change)
    with pytest.raises(delivery.Stop):
        delivery.check_pr(data)
        delivery.pending_replies(data)


def test_never_targets_main(data):
    data["pr"]["head"] = data["target"]["branch"] = "main"
    with pytest.raises(delivery.Stop):
        delivery.check_pr(data)


def record_reply(data, marker):
    data["comments"].append(
        {"id": 21, "user": {"login": "maintainer"}, "in_reply_to_id": 12, "body": marker}
    )
    data["threads"][0]["comments"].append(
        {"database_id": 21, "author": {"login": "maintainer"}, "body": marker}
    )


def test_resumes_only_missing_replies(data):
    thread = data["threads"][0]
    thread["head_sha"] = FIX
    data["threads"].append(deepcopy(thread))
    with pytest.raises(delivery.Stop, match="ambiguous"):
        delivery.pending_replies(data, FIX)
    data["threads"][1]["comments"][0]["database_id"] = 13
    data["comments"].append(dict(data["comments"][1], id=13))
    data["target"]["roots"].append(13)
    first, second = delivery.pending_replies(data, FIX)
    assert first["marker"] == f"<!-- codex-fix:v1:9:11:12:{FIX} -->"
    thread["comments"].append({"author": {"login": "other"}, "body": first["marker"]})
    assert delivery.pending_replies(data, FIX) == [first, second]
    record_reply(data, first["marker"])
    assert delivery.pending_replies(data, FIX) == [second]
    for current in data["threads"]:
        current["head_sha"] = BASE
    assert delivery.pending_replies(data, BASE)[0]["comment_id"] == 12


@pytest.mark.parametrize(
    "mismatch", ["thread", "comments", "root", "id", "body", "author", "duplicate"]
)
def test_ambiguous_reply_stops_instead_of_reposting(data, mismatch):
    thread = data["threads"][0]
    with pytest.raises(delivery.Stop, match="Stale thread"):
        delivery.pending_replies(data, FIX)
    thread["head_sha"] = FIX
    record_reply(data, delivery.pending_replies(data, FIX)[0]["marker"])
    reply = data["comments"][-1]
    if mismatch == "thread":
        thread["comments"].pop()
    elif mismatch == "comments":
        data["comments"].pop()
    elif mismatch == "root":
        reply["in_reply_to_id"] = 13
    elif mismatch == "id":
        reply["id"] = 22
    elif mismatch == "body":
        reply["body"] += "edited"
    elif mismatch == "author":
        reply["user"]["login"] = "other"
    else:
        data["comments"].append(reply)
    with pytest.raises(delivery.Stop, match="Ambiguous reply"):
        delivery.pending_replies(data, FIX)


@pytest.fixture
def staged(tmp_path, monkeypatch, data):
    # Never inherit the caller's index, signing policy or template hooks.
    for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.setenv("LC_ALL", "C")
    monkeypatch.setenv("GIT_TEMPLATE_DIR", "")
    remote = str(tmp_path / "remote.git")
    monkeypatch.setattr(delivery, "REMOTES", {remote})
    monkeypatch.chdir(tmp_path)
    git = delivery.git
    git("init", "--bare", remote)
    git("init", "-b", BRANCH, "work")
    monkeypatch.chdir(tmp_path / "work")
    git("config", "user.name", "Tester")
    git("config", "user.email", "test@example.org")
    git("remote", "add", "origin", remote)
    path = Path("service.py")
    path.write_text("before\n")
    git("add", "--", str(path))
    git("commit", "-m", "before")
    git("push", "origin", BRANCH)
    head = git("rev-parse", "HEAD")
    data["pr"]["head_sha"] = data["target"]["reviewed"] = data["threads"][0]["head_sha"] = head
    data["comments"][0]["body"] = data["comments"][0]["body"].replace(HEAD, head)
    path.write_text("after\n")
    git("add", "--", str(path))
    data["target"]["tree"] = git("write-tree")
    return data


def test_deliver_once_and_resume_at_every_boundary(staged):
    git = delivery.git
    deliver = delivery.deliver
    assert deliver(staged) == {"next": "commit"}
    assert deliver(staged, push=True) == {"next": "commit"}
    result = deliver(staged, commit="fix: 修正批次驗證")
    fix = git("rev-parse", "HEAD")
    assert result == {"next": "push", "fix": fix}
    assert deliver(staged, commit="fix: again") == result
    assert git("rev-list", "--count", "HEAD") == "2"
    assert deliver(staged, push=True) == {"next": "refresh", "fix": fix}
    assert git("ls-remote", "origin", BRANCH) == f"{fix}\trefs/heads/{BRANCH}"
    with pytest.raises(delivery.Stop, match="Remote branch moved"):
        deliver(staged, push=True)
    staged["pr"]["head_sha"] = fix
    thread = staged["threads"][0]
    thread.update(is_outdated=True, line=None, head_sha=fix)
    assert deliver(staged, push=True)["next"] == "wait"
    ci = {
        "sha": fix,
        "event": "pull_request",
        "name": "CI",
        "id": 101,
        "status": "completed",
        "conclusion": "success",
        "jobs": [
            {"name": name, "run_id": 101, "status": "completed", "conclusion": "success"}
            for name in delivery.REQUIRED
        ],
    }
    for change in ({"sha": HEAD}, {"conclusion": "failure"}, {"jobs": []}, {"event": "push"}):
        staged["ci"] = {**ci, **change}
        with pytest.raises(delivery.Stop, match="CI"):
            deliver(staged)
    for change in ({"run_id": 102}, {"status": "in_progress"}, {"conclusion": "failure"}):
        staged["ci"] = deepcopy(ci)
        staged["ci"]["jobs"][0].update(change)
        with pytest.raises(delivery.Stop, match="CI"):
            deliver(staged)
    staged["ci"] = {**ci, "jobs": ci["jobs"] * 2}
    with pytest.raises(delivery.Stop, match="CI"):
        deliver(staged)
    staged["ci"] = ci
    reply = deliver(staged)
    assert reply["next"] == "reply" and reply["ci"] == 101
    (pending,) = reply["pending"]
    assert pending["comment_id"] == 12
    record_reply(staged, pending["marker"])
    del staged["ci"]
    assert deliver(staged)["next"] == "wait"
    staged["ci"] = {**ci, "status": "in_progress"}
    assert deliver(staged)["next"] == "wait"
    for conclusion in ("failure", "cancelled"):
        staged["ci"] = {**ci, "conclusion": conclusion}
        with pytest.raises(delivery.Stop, match="CI"):
            deliver(staged)
    staged["ci"] = {**ci, "id": 102, "jobs": [dict(j, run_id=102) for j in ci["jobs"]]}
    assert deliver(staged) == {"next": "done", "fix": fix, "ci": 102}
    assert not thread["is_resolved"]


def test_hook_failure_reports_known_cause_without_echoing_private_output(staged):
    hook = Path(".git/hooks/pre-commit")
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(
        "#!/bin/sh\necho 'Ruff lint...................Failed'\n"
        "echo 'files were modified by this hook' >&2\n"
        "echo 'https://user:private-value@example.org' >&2\nexit 1\n"
    )
    hook.chmod(0o755)
    with pytest.raises(delivery.Stop, match="Ruff lint") as exc:
        delivery.deliver(staged, commit="fix: sample")
    assert "files were modified by this hook" in str(exc.value)
    assert "private-value" not in str(exc.value)
    assert delivery.git("rev-list", "--count", "HEAD") == "1"


def test_rejected_push_reports_cause_and_preserves_local_commit(staged):
    fix = delivery.deliver(staged, commit="fix: sample")["fix"]
    hook = Path(delivery.git("remote", "get-url", "origin")) / "hooks/pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho 'private-value' >&2\nexit 1\n")
    hook.chmod(0o755)
    with pytest.raises(delivery.Stop, match="remote rejected") as exc:
        delivery.deliver(staged, push=True)
    assert "private-value" not in str(exc.value)
    assert delivery.git("rev-parse", "HEAD") == fix
    delivery.check_remote(BRANCH, staged["target"]["reviewed"])


def test_stops_on_unverified_git_state(staged):
    git = delivery.git
    staged["pr"]["head_sha"] = FIX
    with pytest.raises(delivery.Stop, match="PR head changed"):
        delivery.deliver(staged)
    staged["pr"]["head_sha"] = git("rev-parse", "HEAD")
    with pytest.raises(delivery.Stop, match="single subject"):
        delivery.deliver(staged, commit="one\ntwo")
    Path("extra").touch()
    with pytest.raises(delivery.Stop, match="untracked"):
        delivery.deliver(staged)
    git("add", "extra")
    with pytest.raises(delivery.Stop, match="tested tree"):
        delivery.deliver(staged)
    Path("service.py").write_text("dirty")
    with pytest.raises(delivery.Stop, match="diff"):
        delivery.deliver(staged)
    assert git("rev-list", "--count", "HEAD") == "1"


def test_wrong_push_url_or_unrelated_commit(staged):
    git = delivery.git
    git("commit", "--allow-empty", "--only", "-m", "other")
    git("commit", "-m", "fix")
    with pytest.raises(delivery.Stop, match="single fix"):
        delivery.deliver(staged, push=True)
    git("remote", "set-url", "--push", "origin", "other")
    with pytest.raises(delivery.Stop, match="origin"):
        delivery.deliver(staged, push=True)
    delivery.check_remote(BRANCH, staged["target"]["reviewed"])
