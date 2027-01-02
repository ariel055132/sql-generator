"""Stage a whole batch before publishing only its explicitly named SQL files."""

import os
import shutil
import stat
from contextlib import suppress
from pathlib import Path
from tempfile import mkdtemp


def _check_directory(path: Path) -> None:
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise OSError(f"Expected a directory, not a file or symbolic link: {path}")


def _existing(path: Path, force: bool) -> os.stat_result | None:
    try:
        status = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(status.st_mode) or status.st_nlink != 1:
        raise OSError(f"Refusing to replace a link or non-regular file: {path}")
    if not force:
        raise FileExistsError(f"Output exists: {path}. Use --force to replace matching files.")
    return status


def _make_directory(path: Path, created: list[Path]) -> None:
    if not path.exists():
        if path.parent != path:
            _make_directory(path.parent, created)
        try:
            path.mkdir()
            created.append(path)
        except FileExistsError:
            # A different process may have created the directory first.
            _check_directory(path)
    _check_directory(path)


def _rollback(published: list[tuple[Path, Path | None, os.stat_result]]) -> list[str]:
    failures = []
    for target, backup, installed in reversed(published):
        try:
            if backup is not None and not os.path.samestat(installed, target.lstat()):
                raise OSError(f"File changed during rollback: {target}")
            if backup is None:
                target.unlink()
            else:
                backup.replace(target)
        except OSError as exc:
            failures.append(str(exc))
    return failures


class SqlFileWriter:
    def write(self, output_dir: Path, files: dict[str, str], force: bool) -> None:
        """Publish relative <workbook>/<table>.sql paths without clearing the directory."""
        if output_dir.suffix.lower() == ".sql":
            raise OSError("Specify a directory with -o/--output-dir, not a .sql filename")
        for parent in output_dir.parents:
            if parent.is_symlink():
                raise OSError(f"Output path crosses a symbolic link: {parent}")
        _check_directory(output_dir)
        targets = {}
        for key in files:
            relative = Path(key)
            if (
                relative.anchor
                or len(relative.parts) != 2
                or ".." in relative.parts
                or relative.suffix != ".sql"
            ):
                raise OSError(f"Invalid SQL output path: {key}")
            target = output_dir / relative
            _check_directory(target.parent)
            targets[target] = _existing(target, force)

        created: list[Path] = []
        published: list[tuple[Path, Path | None, os.stat_result]] = []
        staging = None
        keep_backups = False
        try:
            _make_directory(output_dir, created)
            staging = Path(mkdtemp(prefix=".sql-generator-", dir=output_dir))
            for key, text in files.items():
                staged = staging / key
                staged.parent.mkdir(exist_ok=True)
                staged.write_bytes(text.encode("utf-8"))
                staged.chmod(0o600)

            for target, previous in targets.items():
                relative = target.relative_to(output_dir)
                staged = staging / relative
                installed = staged.stat()
                _make_directory(target.parent, created)
                backup = None
                if previous is None:
                    # Atomic no-clobber, even when another writer wins after preflight.
                    os.link(staged, target)
                else:
                    current = _existing(target, force)
                    if not current or not os.path.samestat(previous, current):
                        raise OSError(f"Output changed during generation: {target}")
                    backup = staged.with_suffix(".bak")
                    os.link(target, backup)
                    staged.replace(target)
                published.append((target, backup, installed))
        except BaseException as exc:
            failures = _rollback(published)
            if failures:
                keep_backups = True
                raise OSError(
                    f"Could not fully restore output. Recovery files: {staging}. "
                    + " | ".join(failures)
                ) from exc
            raise
        finally:
            if staging is not None and not keep_backups:
                shutil.rmtree(staging)
            for path in reversed(created):
                # Never remove a directory that another process has populated.
                with suppress(OSError):
                    path.rmdir()
