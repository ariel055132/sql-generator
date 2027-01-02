"""Check the initial-review contract without a network, subscription or GitHub writes."""

import json
import subprocess
from copy import deepcopy
from types import SimpleNamespace

import pytest
import yaml

from scripts import claude_review as cr

HEAD = "a" * 40
BASE = "b" * 40
REPOSITORY = {"id": 17, "full_name": cr.REPO, "private": False, "visibility": "public"}
FAKE_SECRET = "sk-ant-" + "test"
FILE = {
    "filename": "src/service.py",
    "patch": "@@ -48,2 +48,2 @@\n context\n-old\n+new\n@@ -80 +80,2 @@\n code\n+more",
    "additions": 2,
    "deletions": 1,
}
FINDING = {
    "priority": "P1",
    "anchor": 2,
    "title": "未完整驗證",
    "body": "前一份無效時仍會寫入，應先驗證整批並補測。",
}
BOT_REVIEW = {"state": "COMMENTED", "user": {"login": cr.BOT}, "body": cr.MARKER}


@pytest.fixture
def run(tmp_path, monkeypatch):
    pr = {
        "state": "open",
        "draft": False,
        "changed_files": 1,
        "user": {"type": "User", "login": "author"},
        "head": {"sha": HEAD, "repo": REPOSITORY.copy(), "ref": "example"},
        "base": {"sha": BASE, "repo": REPOSITORY.copy(), "ref": "main"},
    }
    event = {
        "action": "completed",
        "repository": REPOSITORY,
        "workflow_run": {
            "event": "pull_request",
            "conclusion": "success",
            "path": ".github/workflows/claude-review-request.yml",
            "actor": {"type": "User", "login": "sender"},
            "triggering_actor": {"type": "User", "login": "rerunner"},
            "head_repository": {"id": 17},
            "head_branch": "example",
            "head_sha": HEAD,
            "pull_requests": [
                {
                    "number": 13,
                    "head": {"sha": HEAD, "ref": "example", "repo": {"id": 17}},
                    "base": {"sha": BASE, "ref": "main", "repo": {"id": 17}},
                }
            ],
        },
    }
    for k, v in {
        "GITHUB_REPOSITORY": cr.REPO,
        "GITHUB_EVENT_NAME": "workflow_run",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_ACTOR": "author",
        "GITHUB_TRIGGERING_ACTOR": "other",
        "GITHUB_EVENT_PATH": str(tmp_path / "event"),
        "GITHUB_OUTPUT": str(tmp_path / "out"),
        "GITHUB_SHA": BASE,
    }.items():
        monkeypatch.setenv(k, v)
    (tmp_path / "event").write_text(json.dumps(event))
    state = SimpleNamespace(
        pr=pr,
        files=[FILE.copy()],
        history=[],
        posts=[],
        levels={},
        findings=[FINDING.copy()],
        calls=[],
        tmp=tmp_path,
    )

    def fake_api(path, payload=None):
        state.calls.append(path)
        if path.startswith("collaborators/"):
            return {"permission": state.levels.get(path.split("/")[1], "write")}
        if path == "pulls/13":
            return deepcopy(pr)
        if path == "pulls/13/files?per_page=100":
            return state.files
        if path.startswith("pulls/13/reviews?"):
            start = (int(path.split("=")[-1]) - 1) * 100
            return state.history[start : start + 100]
        assert path == "pulls/13/reviews" and payload
        state.posts.append(payload)
        state.history.append(BOT_REVIEW)
        return {"commit_id": payload["commit_id"], "state": "COMMENTED", "id": 42}

    def fake_claude(prompt, binary):
        assert (cr.ROOT / "REVIEW.md").read_text() in prompt
        assert "[2] +new" in prompt
        return {"findings": state.findings}

    def generate():
        cr.process("prepare", tmp_path)
        assert (tmp_path / "out").read_text() == "ready=true\n"
        cr.process("review", tmp_path)
        report = (tmp_path / "out").read_text().split("report=", 1)[1].strip()
        monkeypatch.setenv("REVIEW_REPORT", report)

    monkeypatch.setattr(cr, "api", fake_api)
    monkeypatch.setattr(cr, "call_claude", fake_claude)
    state.generate = generate
    return state


def test_review_request_and_main_workflow_are_separate():
    request = yaml.load((cr.ROOT / cr.REQUEST).read_text(), Loader=yaml.BaseLoader)
    review = yaml.load(
        (cr.ROOT / ".github/workflows/claude-review.yml").read_text(), Loader=yaml.BaseLoader
    )
    assert request["on"] == {
        "pull_request": {
            "branches": ["main"],
            "types": ["opened", "ready_for_review", "reopened", "synchronize"],
        }
    }
    assert request["permissions"] == {} and list(request["jobs"]) == ["request"]
    job = request["jobs"]["request"]
    assert not {"environment", "permissions", "secrets", "uses"} & job.keys()
    assert "draft" in job["if"] and "head.repo.full_name" in job["if"]
    [step] = job["steps"]
    assert set(step) == {"name", "run"} and step["run"].startswith("echo '")
    assert review["on"] == {
        "workflow_run": {"workflows": [request["name"]], "types": ["completed"]}
    }
    assert review["permissions"] == {}
    assert "workflow_run.pull_requests[0].number" in review["concurrency"]["group"]
    reviewer, publisher = review["jobs"]["review"], review["jobs"]["publish"]
    assert reviewer["environment"]["name"] == "claude-review"
    assert reviewer["permissions"] == {"contents": "read", "pull-requests": "read"}
    assert "environment" not in publisher
    assert publisher["permissions"] == {"contents": "read", "pull-requests": "write"}
    for job in (reviewer, publisher):
        checkout, *steps = job["steps"]
        assert checkout["with"] == {"ref": "${{ github.sha }}", "persist-credentials": "false"}
        assert all("uses" not in step for step in steps)
        assert all(
            ("CLAUDE_CODE_OAUTH_TOKEN" in s.get("env", {})) == (s.get("id") == "claude")
            for s in steps
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("event", "push"),
        ("conclusion", "failure"),
        ("path", ".github/workflows/other.yml"),
        ("head_repository", {"id": 18}),
        ("head_sha", "c" * 40),
        ("head_branch", "other"),
        ("actor", {"type": "Bot", "login": "bot"}),
        ("triggering_actor", {"type": "Bot", "login": "bot"}),
    ],
)
def test_wrong_request_cannot_send_code(run, field, value):
    path = run.tmp / "event"
    event = json.loads(path.read_text())
    event["workflow_run"][field] = value
    path.write_text(json.dumps(event))
    cr.process("prepare", run.tmp)
    assert not any("/files" in q for q in run.calls) and not (run.tmp / "out").exists()


@pytest.mark.parametrize("n", [0, 2])
def test_do_not_guess_pr_from_branch_or_title(run, n):
    path = run.tmp / "event"
    event = json.loads(path.read_text())
    event["workflow_run"]["pull_requests"] *= n
    path.write_text(json.dumps(event))
    with pytest.raises(cr.ReviewError, match="GitHub-linked"):
        cr.process("prepare", run.tmp)
    assert not run.calls


@pytest.mark.parametrize("side", ["head", "base"])
def test_wrong_linked_repository(run, side):
    path = run.tmp / "event"
    event = json.loads(path.read_text())
    event["workflow_run"]["pull_requests"][0][side]["repo"]["id"] = 18
    path.write_text(json.dumps(event))
    cr.process("prepare", run.tmp)
    assert not run.calls


@pytest.mark.parametrize("login", ["sender", "rerunner"])
def test_upstream_actors_rechecked_before_post(run, login):
    run.generate()
    run.levels[login] = "read"
    cr.process("publish", run.tmp)
    assert not run.posts


def test_publish_one_review_and_never_repeat_initial(run):
    run.files[0]["previous_filename"] = "old.py"
    run.findings.extend(
        [dict(FINDING, anchor=1, priority="P2"), dict(FINDING, anchor=3, priority="P3")]
    )
    run.generate()
    cr.process("publish", run.tmp)
    [post] = run.posts
    assert post["event"] == "COMMENT" and post["commit_id"] == HEAD
    assert HEAD in post["body"] and cr.MARKER in post["body"]
    assert [(c["line"], c["side"]) for c in post["comments"]] == [
        (49, "RIGHT"),
        (49, "LEFT"),
        (81, "RIGHT"),
    ]
    assert all(
        c["path"] == FILE["filename"] and FINDING["body"] in c["body"] for c in post["comments"]
    )
    cr.process("publish", run.tmp)
    run.calls.clear()
    cr.process("prepare", run.tmp)
    assert not any("/files" in q for q in run.calls)
    assert len(run.posts) == 1


def test_clean_summary_and_untrusted_marker(run):
    run.history = [dict(BOT_REVIEW, user={"login": "someone"})]
    run.findings = []
    run.generate()
    cr.process("publish", run.tmp)
    [post] = run.posts
    assert "未發現" in post["body"] and "comments" not in post


def test_follow_pagination_and_keep_prior_review_after_push(run):
    run.history = [dict(BOT_REVIEW, body="other")] * 100 + [
        dict(BOT_REVIEW, body=cr.MARKER + " older head")
    ]
    cr.process("prepare", run.tmp)
    assert run.calls[-1].endswith("page=2")
    assert not (run.tmp / "out").exists()


@pytest.mark.parametrize(
    "condition", ["draft", "closed", "fork", "new_head", "new_base", "bot", "actor", "author"]
)
def test_revalidate_before_publish(run, condition):
    run.generate()
    if condition == "draft":
        run.pr["draft"] = True
    elif condition == "closed":
        run.pr["state"] = "closed"
    elif condition == "fork":
        run.pr["head"]["repo"] = {"full_name": "other/repo"}
    elif condition == "new_head":
        run.pr["head"]["sha"] = "c" * 40
    elif condition == "new_base":
        run.pr["base"]["sha"] = "d" * 40
    elif condition == "bot":
        run.pr["user"]["type"] = "Bot"
    else:
        run.levels["author" if condition == "author" else "other"] = "read"
    cr.process("publish", run.tmp)
    assert not run.posts


@pytest.mark.parametrize(
    "update",
    [
        {"patch": None},
        {"deletions": 20},
        {"patch": "@@ -1,3 +1,3 @@\n-a\n+b"},
        {"patch": "@@ -0,0 +1 @@\n-x"},
        {"filename": "output/demo.sql"},
        {"filename": "input/book.xlsx"},
        {"previous_filename": ".env"},
        {"patch": "@@ -0,0 +1 @@\n+" + FAKE_SECRET, "deletions": 0, "additions": 1},
    ],
)
def test_incomplete_or_protected_diff_stops(run, update):
    run.files[0].update(update)
    with pytest.raises(cr.ReviewError):
        cr.process("prepare", run.tmp)
    assert not (run.tmp / "out").exists()


def test_base_context_only_from_small_trusted_source_files(monkeypatch, tmp_path):
    monkeypatch.setattr(cr, "ROOT", tmp_path)
    path = "src/sql_generator/service.py"
    source = tmp_path / path
    source.parent.mkdir(parents=True)
    source.write_text("trusted public source")
    assert cr.base_context(path) == "trusted public source"
    assert cr.base_context("src/sql_generator/../sql_generator/service.py") is None
    assert cr.base_context("scripts/claude_review.py") is None
    assert cr.base_context("src/sql_generator/new.py") is None
    source.with_name("link.py").symlink_to(source)
    assert cr.base_context("src/sql_generator/link.py") is None
    source.write_text("x" * 24_001)
    assert cr.base_context(path) is None
    source.write_text(FAKE_SECRET)
    assert cr.base_context(path) is None


@pytest.mark.parametrize("doc", ["README.md", "REVIEW.md"])
def test_credential_in_trusted_context_blocks_review(run, monkeypatch, doc):
    monkeypatch.setattr(cr, "ROOT", run.tmp)
    for name in ("README.md", "REVIEW.md"):
        (run.tmp / name).write_text(FAKE_SECRET if name == doc else "public")
    with pytest.raises(cr.ReviewError, match="credential"):
        cr.process("prepare", run.tmp)
    assert not (run.tmp / "review-input.json").exists()
    assert not (run.tmp / "out").exists()


def test_private_event_is_ignored_before_api_access(run):
    path = run.tmp / "event"
    event = json.loads(path.read_text())
    event["repository"]["private"] = True
    path.write_text(json.dumps(event))
    cr.process("prepare", run.tmp)
    assert not run.calls and not (run.tmp / "out").exists()


@pytest.mark.parametrize(
    "repo",
    [
        None,
        {"full_name": cr.REPO},
        dict(REPOSITORY, private=True),
        dict(REPOSITORY, visibility="internal"),
    ],
)
@pytest.mark.parametrize("ref", ["head", "base"])
def test_require_public_repository_on_live_pr(run, repo, ref):
    run.pr[ref]["repo"] = repo
    cr.process("prepare", run.tmp)
    assert not (run.tmp / "out").exists()
    assert not any("/files" in path for path in run.calls)


def test_repository_becomes_private_before_publish(run):
    run.generate()
    run.pr["base"]["repo"]["private"] = True
    cr.process("publish", run.tmp)
    assert not run.posts


def test_changed_diff_cannot_retarget_comment(run):
    run.generate()
    run.files[0]["filename"] = "elsewhere.py"
    with pytest.raises(cr.ReviewError, match="diff changed"):
        cr.process("publish", run.tmp)
    assert not run.posts


def test_file_count_and_prompt_budget(run, monkeypatch):
    run.pr["changed_files"] = cr.MAX_FILES + 1
    with pytest.raises(cr.ReviewError, match="file limit"):
        cr.process("prepare", run.tmp)
    run.pr["changed_files"] = 2
    with pytest.raises(cr.ReviewError, match="Incomplete list"):
        cr.process("prepare", run.tmp)
    monkeypatch.setattr(cr, "MAX_BYTES", 10)
    with pytest.raises(cr.ReviewError, match="input limit"):
        cr.make_prompt("test")


@pytest.mark.parametrize(
    "update",
    [
        {"anchor": True},
        {"anchor": 0},
        {"anchor": 4},
        {"path": "fake.py"},
        {"priority": "P4"},
        {"title": "title\nheading"},
        {"body": "請按 https://example.org"},
        {"body": "測試 @everyone"},
        {"body": "秘密 " + FAKE_SECRET},
    ],
)
def test_model_cannot_choose_arbitrary_targets_or_post_unsafe_text(run, update):
    run.findings[0].update(update)
    with pytest.raises(cr.ReviewError):
        run.generate()
    assert not run.posts


def test_invalid_and_duplicate_findings():
    for data in (
        None,
        {},
        {"findings": None},
        {"findings": [FINDING] * 2},
        {"findings": [FINDING] * 11},
    ):
        with pytest.raises(cr.ReviewError):
            cr.validate(data, [{}, {}])


def test_cli_isolated_and_fails_closed(monkeypatch, tmp_path):
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    with pytest.raises(cr.ReviewError, match="Configure"):
        cr.call_claude("diff", tmp_path / "claude")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "local-test-only")
    monkeypatch.setenv("GH_TOKEN", "not-shared")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-shared")
    result = SimpleNamespace(
        returncode=0,
        stdout=json.dumps({"subtype": "success", "is_error": False, "result": '{"findings":[]}'}),
    )

    def fake_cli(cmd, **kwargs):
        assert kwargs["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "local-test-only"
        assert set(kwargs["env"]) == {
            "HOME",
            "PATH",
            "LANG",
            "CLAUDE_CODE_OAUTH_TOKEN",
            "DISABLE_AUTOUPDATER",
        }
        assert kwargs["cwd"] == kwargs["env"]["HOME"] and kwargs["input"] == "diff"
        assert cmd[cmd.index("--tools") + 1] == "" and "--strict-mcp-config" in cmd
        assert (
            "--disable-slash-commands" in cmd and kwargs["capture_output"] and kwargs["timeout"] > 0
        )
        return result

    monkeypatch.setattr(subprocess, "run", fake_cli)
    assert cr.call_claude("diff", tmp_path / "claude") == {"findings": []}
    result.stdout = json.dumps(
        {"subtype": "success", "is_error": False, "result": '{"findings":["local-test-only"]}'}
    )
    with pytest.raises(cr.ReviewError, match="sensitive"):
        cr.call_claude("diff", tmp_path / "claude")
    result.returncode = 1
    with pytest.raises(cr.ReviewError, match="failed"):
        cr.call_claude("diff", tmp_path / "claude")


@pytest.mark.parametrize(
    "envelope",
    [
        '{"subtype":"success","is_error":true,"result":"{}"}',
        '{"subtype":"error","is_error":false,"result":"{}"}',
        '{"subtype":"error","subtype":"success","is_error":false,"result":"{}"}',
        json.dumps(
            {"subtype": "success", "is_error": False, "result": '{"findings":[{}],"findings":[]}'}
        ),
    ],
)
def test_ambiguous_or_failed_review_produces_no_report(monkeypatch, tmp_path, envelope):
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "local-test-only")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    monkeypatch.setattr(
        subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=envelope)
    )
    (tmp_path / "review-input.json").write_text(
        json.dumps({"prompt": "diff", "anchors": [], "hash": "test"})
    )
    with pytest.raises(cr.ReviewError, match="Incomplete|Duplicate"):
        cr.review(tmp_path)
    assert not (tmp_path / "out").exists()


def test_cli_timeout_is_not_a_clean_review(monkeypatch, tmp_path):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("claude", 240)

    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "local-test-only")
    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(subprocess.TimeoutExpired):
        cr.call_claude("diff", tmp_path / "claude")
