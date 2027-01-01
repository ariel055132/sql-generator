"""Validate whole workbooks and publish one script for each of their tables."""

from pathlib import Path
from unicodedata import normalize

from sql_generator.generators.base import SqlGenerator
from sql_generator.models.validation import SchemaReport
from sql_generator.readers.excel_reader import ExcelSchemaReader
from sql_generator.validators.schema_validator import SchemaValidator
from sql_generator.writers.sql_file_writer import SqlFileWriter


class SchemaService:
    def __init__(
        self,
        reader: ExcelSchemaReader,
        validator: SchemaValidator,
        generator: SqlGenerator,
        writer: SqlFileWriter,
    ):
        self._reader = reader
        self._validator = validator
        self._generator = generator
        self._writer = writer

    def validate(self, source: Path) -> SchemaReport:
        report = self._reader.read(source)
        report.errors.extend(self._validator.validate(report.tables))
        return report

    def generate(self, source: Path, output_dir: Path, force: bool) -> SchemaReport:
        return self.generate_batch([source], output_dir, force)[source]

    def generate_batch(
        self, sources: list[Path], output_dir: Path, force: bool
    ) -> dict[Path, SchemaReport]:
        if not sources:
            raise OSError("No .xlsx workbooks found in input/")
        reports: dict[Path, SchemaReport] = {}
        folders: dict[str, Path] = {}
        for source in sources:
            # Excel files with distinct paths can share an output directory on macOS.
            key = normalize("NFC", source.stem).casefold()
            if key in {"", ".", ".."}:
                raise OSError(f"Invalid workbook filename: {source}")
            if key == "legacy" and output_dir.resolve().name.casefold() == "output":
                raise OSError(
                    "output/legacy is reserved for archived SQL. Use a different -o directory or rename the workbook."
                )
            if key in folders:
                raise OSError(f"Output directory collision: {folders[key]} and {source}")
            folders[key] = source
            reports[source] = self.validate(source)
        if any(not report.is_valid() for report in reports.values()):
            return reports

        # A single explicitly selected workbook can itself be a link to a
        # regular file with a .sql extension. Preserve all input file identities.
        source_ids = {(s.st_dev, s.st_ino) for s in (path.stat() for path in sources)}
        files: dict[str, str] = {}
        for source, report in reports.items():
            for table in report.tables:
                relative = Path(source.stem) / f"{table.table_name}.sql"
                target = output_dir / relative
                if target.exists():
                    status = target.stat()
                    if (status.st_dev, status.st_ino) in source_ids:
                        raise OSError(f"Output refers to an input workbook: {target}")
                files[str(relative)] = self._generator.generate([table])
        self._writer.write(output_dir, files, force)
        return reports
