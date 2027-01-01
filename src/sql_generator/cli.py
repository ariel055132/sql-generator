"""CLI for interactive shells and non-interactive jobs."""

from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import typer

from sql_generator.generators.oracle import OracleSqlGenerator
from sql_generator.models.validation import SchemaReport
from sql_generator.readers.excel_reader import ExcelSchemaReader
from sql_generator.service import SchemaService
from sql_generator.validators.schema_validator import SchemaValidator
from sql_generator.writers.sql_file_writer import SqlFileWriter

app = typer.Typer(
    help="Validate Excel schemas and generate Oracle DDL offline.",
    add_completion=False,
    pretty_exceptions_enable=False,
    rich_markup_mode=None,
)
_Input = Annotated[Path, typer.Option("--input", "-i", help="Excel schema workbook (.xlsx).")]
_Database = Annotated[str, typer.Option("--database", "-d", help="Target database (oracle).")]


@app.callback(invoke_without_command=True)
def _root(
    ctx: typer.Context,
    show_version: Annotated[bool, typer.Option("--version", help="Show version and exit.")] = False,
) -> None:
    if show_version:
        typer.echo(f"sql-generator {version('sql-generator')}")
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help(), err=True)
        raise typer.Exit(2)


def _service(database: str) -> SchemaService:
    if database.lower() != "oracle":
        raise typer.BadParameter("Only oracle is supported", param_hint="--database")
    return SchemaService(
        ExcelSchemaReader(), SchemaValidator(), OracleSqlGenerator(), SqlFileWriter()
    )


def _report(reports: dict[Path, SchemaReport]) -> None:
    error_count = 0
    for source, report in reports.items():
        for issue in report.errors:
            location = issue.sheet_name
            if issue.cell_reference:
                location += f"!{issue.cell_reference}"
            typer.echo(f"{source}: [{issue.code}] {location} - {issue.message}", err=True)
            error_count += 1
    if error_count:
        typer.echo(f"Validation failed. Total errors: {error_count}", err=True)
        raise typer.Exit(1)

    tables = [table for report in reports.values() for table in report.tables]
    indexes = [idx for t in tables for idx in t.indexes]
    unique = sum(idx.unique for idx in indexes)
    typer.echo("Validation passed.")
    typer.echo(f"Workbooks: {len(reports)}")
    typer.echo(f"Tables: {len(tables)}")
    typer.echo(f"Columns: {sum(len(t.columns) for t in tables)}")
    typer.echo(f"Sequences: {len(tables)}")
    typer.echo(f"Indexes: {len(indexes) - unique}")
    typer.echo(f"Unique keys: {unique}")
    typer.echo("Errors: 0")


@app.command()
def validate(input: _Input, database: _Database = "oracle") -> None:
    """Check all listed tables without writing a SQL file."""
    _report({input: _service(database).validate(input)})


def _batch_sources() -> list[Path]:
    folder = Path("input")
    if not folder.is_dir():
        raise OSError("Missing input/ directory. Add .xlsx workbooks there or specify -i FILE.")
    return sorted(
        (
            p
            for p in folder.iterdir()
            if not p.name.startswith((".", "~$"))
            and p.suffix.lower() == ".xlsx"
            and not p.is_symlink()
            and p.is_file()
        ),
        key=lambda p: (p.name.casefold(), p.name),
    )


@app.command()
def generate(
    input: Annotated[
        Path | None,
        typer.Option("--input", "-i", help="One workbook. Omit for all .xlsx files in input/."),
    ] = None,
    output_dir: Annotated[
        Path, typer.Option("--output-dir", "-o", help="Root for <workbook>/<table>.sql.")
    ] = Path("output"),
    database: _Database = "oracle",
    force: Annotated[
        bool,
        typer.Option(
            "--force", "-f", help="Accepted for compatibility. Overwriting is the default."
        ),
    ] = True,
) -> None:
    """Generate one UTF-8 SQL file per table. Overwrite matching files after validation."""
    service = _service(database)
    if output_dir.suffix.lower() == ".sql":
        raise typer.BadParameter(
            "Use a directory, not a .sql file. Example: -o output/", param_hint="--output-dir"
        )
    if input is None:
        reports = service.generate_batch(_batch_sources(), output_dir, force)
    else:
        reports = {input: service.generate(input, output_dir, force)}
    _report(reports)
    for source, report in reports.items():
        typer.echo(f"Output: {output_dir / source.stem}/")
        for table in report.tables:
            typer.echo(f"  {table.table_name}.sql")
    typer.echo(f"Generated: {sum(len(r.tables) for r in reports.values())} files")


def main() -> None:
    try:
        app()
    except OSError as exc:
        typer.echo(f"File error: {exc}", err=True)
        raise SystemExit(2) from exc
    except Exception as exc:
        typer.echo(f"Internal error: {exc}", err=True)
        raise SystemExit(3) from exc


if __name__ == "__main__":
    main()
