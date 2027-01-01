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
