"""Exercise the publication boundary using only disposable output trees."""

import os
from pathlib import Path

import pytest

from sql_generator.writers.sql_file_writer import SqlFileWriter


def test_rollback_restores_files_across_workbooks(tmp_path, monkeypatch):
    root = tmp_path / "output"
    old = root / "book1" / "OLD.sql"
    last = root / "book3" / "LAST.sql"
    for path in (old, last):
        path.parent.mkdir(parents=True)
        path.write_bytes(b"original")
    replace = Path.replace

    def fail_last(self, target):
        if target == last:
            assert old.read_text() == "changed"
            assert (root / "book2" / "NEW.sql").exists()
            raise PermissionError("last write blocked")
        return replace(self, target)

    monkeypatch.setattr(Path, "replace", fail_last)
    with pytest.raises(PermissionError, match="last write"):
        SqlFileWriter().write(
            root,
            {"book1/OLD.sql": "changed", "book2/NEW.sql": "new", "book3/LAST.sql": "last"},
            True,
        )
    assert old.read_bytes() == last.read_bytes() == b"original"
    assert set(root.iterdir()) == {old.parent, last.parent}


def test_failed_stage_never_publishes(tmp_path, monkeypatch):
    root = tmp_path / "outer" / "output"
    write = Path.write_bytes

    def fail_second(self, data):
        if self.name == "TWO.sql":
            raise OSError("storage full")
        return write(self, data)

    monkeypatch.setattr(Path, "write_bytes", fail_second)
    with pytest.raises(OSError, match="storage full"):
        SqlFileWriter().write(root, {"demo/ONE.sql": "ok", "demo/TWO.sql": "oops"}, False)
    assert not (tmp_path / "outer").exists()


def test_concurrent_file_is_not_overwritten_or_removed(tmp_path, monkeypatch):
    root = tmp_path / "output"
    link = os.link

    def race(src, dst):
        if dst.name == "SECOND.sql":
            dst.write_bytes(b"competitor")
        return link(src, dst)

    monkeypatch.setattr(os, "link", race)
    with pytest.raises(FileExistsError):
        SqlFileWriter().write(root, {"demo/FIRST.sql": "ok", "demo/SECOND.sql": "racing"}, False)
    second = root / "demo" / "SECOND.sql"
    assert second.read_bytes() == b"competitor"
    assert set(root.rglob("*")) == {second.parent, second}


def test_replaced_target_aborts_publish_and_rolls_back_earlier_files(tmp_path, monkeypatch):
    root = tmp_path / "output"
    folder = root / "book"
    folder.mkdir(parents=True)
    old, new, last = folder / "OLD.sql", folder / "NEW.sql", folder / "LAST.sql"
    old.write_bytes(b"original")
    last.write_bytes(b"previous")
    replacement = tmp_path / "replacement"
    replacement.write_bytes(b"other writer")
    link = os.link

    def replace_after_publish(src, dst):
        link(src, dst)
        if dst == new:
            assert old.read_bytes() == b"changed" and new.read_bytes() == b"created"
            # Replace the file itself between preflight and the last publication.
            replacement.replace(last)

    monkeypatch.setattr(os, "link", replace_after_publish)
    files = {"book/OLD.sql": "changed", "book/NEW.sql": "created", "book/LAST.sql": "last"}
    with pytest.raises(OSError, match="Output changed during generation") as error:
        SqlFileWriter().write(root, files, True)
    assert str(last) in str(error.value)
    assert last.read_bytes() == b"other writer"
    assert old.read_bytes() == b"original"
    assert set(root.rglob("*")) == {folder, old, last}


def test_rollback_preserves_external_replacement_and_reports_backup(tmp_path, monkeypatch):
    root = tmp_path / "output"
    first = root / "book" / "FIRST.sql"
    first.parent.mkdir(parents=True)
    first.write_bytes(b"original")
    replacement = tmp_path / "replacement"
    replacement.write_bytes(b"other writer")
    last = first.with_name("LAST.sql")
    link = os.link

    def fail_last(src, dst):
        if dst == last:
            assert first.read_bytes() == b"changed"
            replacement.replace(first)
            raise PermissionError("last write blocked")
        return link(src, dst)

    monkeypatch.setattr(os, "link", fail_last)
    with pytest.raises(OSError, match="File changed during rollback") as error:
        SqlFileWriter().write(root, {"book/FIRST.sql": "changed", "book/LAST.sql": "last"}, True)
    (recovery,) = root.glob(".sql-generator-*")
    assert f"Recovery files: {recovery}" in str(error.value)
    assert (recovery / "book" / "FIRST.bak").read_bytes() == b"original"
    assert first.read_bytes() == b"other writer" and not last.exists()


def test_symlink_created_during_mkdir_does_not_redirect_output(tmp_path, monkeypatch):
    root = tmp_path / "output"
    outside = tmp_path / "outside"
    outside.mkdir()
    mkdir = Path.mkdir

    def race(self, *args, **kwargs):
        if self == root / "book":
            self.symlink_to(outside, target_is_directory=True)
        return mkdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", race)
    with pytest.raises(OSError, match="Expected a directory"):
        SqlFileWriter().write(root, {"book/TEST.sql": "new"}, True)
    assert (root / "book").is_symlink()
    assert not list(outside.iterdir())


def test_reject_sql_filename_as_output_directory(tmp_path):
    with pytest.raises(OSError, match="Specify a directory"):
        SqlFileWriter().write(tmp_path / "merged.SQL", {"book/TABLE.sql": "sql"}, True)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("level", ["root", "book", "file"])
def test_symlinks_do_not_redirect_writes(tmp_path, level):
    root = tmp_path / "output"
    target = root / "book" / "TEST.sql"
    outside = tmp_path / "outside"
    outside.mkdir()
    original = outside / "original.sql"
    original.write_bytes(b"keep")
    link = {"root": root, "book": target.parent, "file": target}[level]
    link.parent.mkdir(exist_ok=True, parents=True)
    link.symlink_to(original if level == "file" else outside)
    with pytest.raises(OSError):
        SqlFileWriter().write(root, {"book/TEST.sql": "changed"}, True)
    assert original.read_bytes() == b"keep" and list(outside.iterdir()) == [original]


@pytest.mark.parametrize("key", ["../OUT.sql", "/abs/name.sql", "demo/file.xlsx", "plain.sql"])
def test_invalid_targets_do_not_create_output(tmp_path, key):
    with pytest.raises(OSError):
        SqlFileWriter().write(tmp_path / "output", {key: "sql"}, False)
    assert not list(tmp_path.iterdir())


def test_keep_backup_when_restore_itself_fails(tmp_path, monkeypatch):
    a = tmp_path / "book" / "A.sql"
    a.parent.mkdir()
    b = a.with_name("B.sql")
    a.write_bytes(b"original")
    b.write_bytes(b"untouched")
    replace = Path.replace

    def fail(self, target):
        if target == b or self.suffix == ".bak":
            raise PermissionError("blocked")
        return replace(self, target)

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(OSError, match="Recovery files"):
        SqlFileWriter().write(tmp_path, {"book/A.sql": "new", "book/B.sql": "new"}, True)
    (backup,) = tmp_path.glob(".sql-generator-*/book/A.bak")
    assert backup.read_bytes() == b"original"
    assert b.read_bytes() == b"untouched"


def test_rollback_preserves_replacement_of_new_file(tmp_path, monkeypatch):
    root = tmp_path / "output"
    first = root / "book" / "FIRST.sql"
    last = first.with_name("LAST.sql")
    replacement = tmp_path / "replacement"
    replacement.write_bytes(b"other writer")
    link = os.link

    def fail_last(src, dst):
        if dst == last:
            assert first.read_bytes() == b"new"
            replacement.replace(first)
            raise PermissionError("last write blocked")
        return link(src, dst)

    monkeypatch.setattr(os, "link", fail_last)
    with pytest.raises(OSError, match="File changed during rollback"):
        SqlFileWriter().write(root, {"book/FIRST.sql": "new", "book/LAST.sql": "last"}, True)
    assert first.read_bytes() == b"other writer"
    assert not last.exists()
