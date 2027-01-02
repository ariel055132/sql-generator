"""Test real subprocess exit codes and streams, without interactive stdin."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from sql_generator import cli


@pytest.fixture
def run_cli(tmp_path):
    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "sql_generator.cli", *map(str, args)],
            cwd=tmp_path,
            env={**os.environ, "PYTHONUTF8": "1"},
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=15,
            text=True,
            encoding="utf-8",
            check=False,
        )

    return run


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--version"], "sql-generator 1.1.1"),
        (["--help"], "validate"),
        (["generate", "--help"], "--force"),
    ],
)
def test_info(run_cli, args, message):
    result = run_cli(*args)
    assert result.returncode == 0 and message in result.stdout
    assert not result.stderr


def test_validate_only(run_cli, book, save_book, tmp_path):
    source = save_book(book)
    original = source.read_bytes()
    result = run_cli("validate", "-i", source)
    assert result.returncode == 0 and not result.stderr
    assert "Tables: 1" in result.stdout and "Indexes: 1" in result.stdout
    assert "Columns: 6" in result.stdout and "Unique keys: 1" in result.stdout
    assert list(tmp_path.iterdir()) == [source] and source.read_bytes() == original


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["generate"],
        ["validate"],
        ["generate", "-i", "demo.xlsx", "--output", "old.sql"],
        ["validate", "-i", "missing.xlsx"],
        ["validate", "-i", "bad.xlsx"],
        ["validate", "-i", "bad.xls"],
        ["validate", "-i", "demo.xlsx", "-d", "postgres"],
        ["generate", "-i", "demo.xlsx", "-o", "no_folder/new.sql"],
        ["generate", "-i", "demo.xlsx", "-o", "demo.xlsx", "--force"],
        ["generate", "-i", "demo.xlsx", "-o", "bad.xlsx", "--force"],
    ],
)
def test_usage_and_file_errors(run_cli, book, save_book, tmp_path, args):
    source = save_book(book, "demo.xlsx")
    original = source.read_bytes()
    (tmp_path / "bad.xlsx").write_bytes(b"broken")
    result = run_cli(*args)
    assert result.returncode == 2 and result.stderr
    assert source.read_bytes() == original and not list(tmp_path.rglob("*.sql"))


def test_single_file_overwrites_by_default_and_accepts_legacy_flags(
    run_cli, book, save_book, tmp_path
):
    source = save_book(book, "資料 表.xlsx")
    root = tmp_path / "custom" / "release"
    output = root / source.stem / "DEMO.sql"
    command = ["generate", "--input", source, "--output-dir", root, "--database", "oracle"]
    result = run_cli(*command)
    assert result.returncode == 0 and not result.stderr
    expected = (Path(__file__).parents[1] / "fixtures" / "demo.sql").read_bytes()
    assert output.read_bytes() == expected
    for flags in ([], ["--force"], ["-f"]):
        output.write_bytes(b"previous")
        result = run_cli(*command, *flags)
        assert result.returncode == 0 and not result.stderr
        assert output.read_bytes() == expected


def test_invalid_input_preserves_output_and_all_diagnostics(run_cli, book, save_book, tmp_path):
    book["DEMO"]["C4"] = "IDX_BAD ON (NO_COL);"
    book["DEMO"]["C3"] = "WRONG"
    book["DEMO"].delete_rows(10, 2)
    book["index"].append([None, "MISSING", None, None, "APP"])
    source = save_book(book)
    root = tmp_path / "out"
    output = root / source.stem / "DEMO.sql"
    result = run_cli("validate", "-i", source)
    assert result.returncode == 1 and not result.stdout
    for message in (
        "[SEQ001] DEMO!C3",
        "[IDX002] DEMO!C4",
        "UPDATED_USER_ID",
        "UPDATED_TIMESTAMP",
        "[SCH002] index!B3",
        "Total errors: 5",
    ):
        assert message in result.stderr
    command = ["generate", "-i", source, "-o", root]
    failed = run_cli(*command)
    assert failed.returncode == 1 and failed.stderr == result.stderr
    assert not root.exists()
    output.parent.mkdir(parents=True)
    output.write_bytes(b"previous")
    failed = run_cli(*command)
    assert failed.returncode == 1 and failed.stderr == result.stderr
    assert output.read_bytes() == b"previous"


@pytest.mark.parametrize("link", ["symlink_to", "hardlink_to"])
def test_source_aliases(run_cli, book, save_book, tmp_path, link):
    source = save_book(book)
    original = source.read_bytes()
    alias = tmp_path / "output" / source.stem / "DEMO.sql"
    alias.parent.mkdir(parents=True)
    getattr(alias, link)(source)
    result = run_cli("generate", "-i", source, "-f")
    assert result.returncode == 2 and alias.samefile(source)
    assert source.read_bytes() == original


def test_internal_failure(monkeypatch, capsys):
    def fail():
        raise RuntimeError("test failure")

    monkeypatch.setattr(cli, "app", fail)
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 3
    assert "Internal error" in capsys.readouterr().err


def test_batch_sorted_workbooks_same_table_names(run_cli, book, save_book, tmp_path):
    folder = tmp_path / "input"
    folder.mkdir()
    sources = {}
    for name, schema in [("科目.xlsx", "GL"), ("beta.XLSX", "OTHER"), ("A demo.xlsx", "APP")]:
        book["index"]["E2"] = schema
        source = save_book(book, folder / name)
        sources[source] = source.read_bytes()
    for name in ("~$open.xlsx", ".hidden.xlsx", "readme.txt", "old.xls"):
        (folder / name).write_bytes(b"not a workbook")
    (folder / "nested").mkdir()
    (folder / "nested" / "sub.xlsx").write_bytes(b"broken")
    (folder / "shortcut.xlsx").symlink_to(source)
    result = run_cli("generate")
    assert result.returncode == 0 and not result.stderr
    assert "Workbooks: 3" in result.stdout and "Generated: 3 files" in result.stdout
    assert result.stdout.index("A demo") < result.stdout.index("beta") < result.stdout.index("科目")
    root = tmp_path / "output"
    assert len(list(root.rglob("*.sql"))) == 3
    for name, schema in [("科目", "GL"), ("beta", "OTHER"), ("A demo", "APP")]:
        sql = (root / name / "DEMO.sql").read_text(encoding="utf-8")
        assert sql.count("CREATE TABLE ") == 1
        assert f"CREATE TABLE {schema}.DEMO (" in sql
    assert all(path.read_bytes() == binary for path, binary in sources.items())


def test_batch_error_blocks_entire_run_and_single_input_is_independent(
    run_cli, book, save_book, tmp_path
):
    folder = tmp_path / "input"
    folder.mkdir()
    good = save_book(book, folder / "A.xlsx")
    book["DEMO"]["E7"] = "V"
    save_book(book, folder / "B.xlsx")
    save_book(book, folder / "C.xlsx")
    root = tmp_path / "output"
    result = run_cli("generate")
    assert result.returncode == 1 and not root.exists()
    assert "B.xlsx: [COL005] DEMO!E7" in result.stderr
    assert "C.xlsx: [COL005] DEMO!E7" in result.stderr
    assert run_cli("generate", "-i", good).returncode == 0
    assert list(root.rglob("*.sql")) == [root / "A" / "DEMO.sql"]
    (root / "A" / "DEMO.sql").write_bytes(b"saved")
    assert run_cli("generate").returncode == 1
    assert (root / "A" / "DEMO.sql").read_bytes() == b"saved"


@pytest.mark.parametrize(
    "invalid_books",
    [("A",), ("B",), ("C",), ("A", "B")],
    ids=["first", "middle", "last", "first-and-middle"],
)
@pytest.mark.parametrize("existing_output", [False, True], ids=["no-output", "existing-output"])
def test_batch_validation_failure_leaves_files_untouched(
    run_cli, book, save_book, tmp_path, invalid_books, existing_output
):
    folder = tmp_path / "input"
    folder.mkdir()
    sources = {}
    for name in ("A", "B", "C"):
        book["DEMO"]["E7"] = "V" if name in invalid_books else None
        source = save_book(book, folder / f"{name}.xlsx")
        sources[source] = source.read_bytes()

    root = tmp_path / "output"
    saved = {}
    if existing_output:
        # Leave C absent so the same run checks both overwrites and new files.
        saved = {
            root / "A" / "DEMO.sql": b"saved A",
            root / "B" / "DEMO.sql": b"saved B",
            root / "MANUAL.sql": b"unrelated",
        }
        for path, content in saved.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

    result = run_cli("generate")

    assert result.returncode == 1 and not result.stdout
    for name in invalid_books:
        assert f"{name}.xlsx: [COL005] DEMO!E7" in result.stderr
    assert f"Validation failed. Total errors: {len(invalid_books)}" in result.stderr.splitlines()
    assert all(path.read_bytes() == original for path, original in sources.items())
    assert root.exists() == existing_output
    assert {path: path.read_bytes() for path in root.rglob("*") if path.is_file()} == saved


def test_batch_overwrites_by_default_and_preserves_unrelated_files(
    run_cli, book, save_book, tmp_path
):
    sources = tmp_path / "input"
    sources.mkdir()
    for name in ["a.xlsx", "b.xlsx"]:
        save_book(book, sources / name)
    root = tmp_path / "output"
    old = root / "b" / "DEMO.sql"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"previous")
    extra = old.with_name("MANUAL.sql")
    extra.write_bytes(b"manual")
    result = run_cli("generate")
    assert result.returncode == 0 and not result.stderr
    first = root / "a" / "DEMO.sql"
    assert b"CREATE TABLE APP.DEMO" in old.read_bytes()
    assert old.read_bytes() == first.read_bytes()
    book["DEMO"]["C2"] = "Updated comment"
    save_book(book, sources / "b.xlsx")
    result = run_cli("generate")
    assert result.returncode == 0 and not result.stderr
    assert b"Updated comment" in old.read_bytes()
    assert b"Updated comment" not in first.read_bytes()
    assert extra.read_bytes() == b"manual"


def test_no_workbooks_and_corrupt_workbook(run_cli, book, save_book, tmp_path):
    folder = tmp_path / "input"
    folder.mkdir()
    (folder / "~$locked.xlsx").touch()
    assert run_cli("generate").returncode == 2
    save_book(book, folder / "good.xlsx")
    (folder / "z.xlsx").write_bytes(b"bad")
    failed = run_cli("generate")
    assert failed.returncode == 2 and "z.xlsx" in failed.stderr
    assert not (tmp_path / "output").exists()


def test_old_output_name_suggests_directory(run_cli, book, save_book, tmp_path):
    result = run_cli("generate", "-i", save_book(book), "-o", "file.sql")
    assert result.returncode == 2 and "--output-dir" in result.stderr
    assert not (tmp_path / "file.sql").exists()


def test_force_never_replaces_actual_workbook_behind_input_link(run_cli, book, save_book, tmp_path):
    dest = tmp_path / "output" / "alias"
    dest.mkdir(parents=True)
    actual = save_book(book, dest / "DEMO.sql")
    original = actual.read_bytes()
    source = tmp_path / "alias.xlsx"
    source.symlink_to(actual)
    result = run_cli("generate", "-i", source, "--force")
    assert result.returncode == 2 and actual.read_bytes() == original


def test_legacy_archive_protected_even_with_force(run_cli, book, save_book, tmp_path):
    archive = tmp_path / "output" / "legacy"
    archive.mkdir(parents=True)
    previous = archive / "DEMO.sql"
    previous.write_bytes(b"v1")
    source = save_book(book, "legacy.xlsx")
    assert run_cli("generate", "-i", source, "-f").returncode == 2
    assert previous.read_bytes() == b"v1"
    assert run_cli("generate", "-i", source, "-o", "other").returncode == 0
    assert (tmp_path / "other" / "legacy" / "DEMO.sql").exists()


def test_custom_output_via_symlink_parent(run_cli, book, save_book, tmp_path):
    directory = tmp_path / "real"
    (directory / "nested").mkdir(parents=True)
    alias = tmp_path / "link"
    alias.symlink_to(directory, target_is_directory=True)
    source = save_book(book)
    result = run_cli("generate", "-i", source, "-o", alias / "nested", "--force")
    assert result.returncode == 2 and not list(directory.rglob("*.sql"))
