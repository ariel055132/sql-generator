"""Translate the fixed workbook layout into typed records without evaluating formulas."""

import re
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.cell.cell import Cell
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.worksheet import Worksheet

from sql_generator.models.schema import ColumnSchema, IndexSchema, TableSchema
from sql_generator.models.validation import SchemaReport, ValidationError
from sql_generator.validators.identifiers import is_identifier

_INDEX = re.compile(r"(?:(INDEX|UNIQUE)\s+)?([A-Z][A-Z0-9_$#]*)\s+ON\s*\(([^()]+)\)")
_KEY = re.compile(r"[A-Z][A-Z0-9_$#]*(?: (?:ASC|DESC))?")


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _default(cell: Cell, data_type: str) -> str | None:
    value = cell.value
    if "CHAR" in data_type or data_type == "CLOB":
        # A blank cell and a literal space have different meanings in SQL.
        if isinstance(value, str):
            return value or None
        if type(value) is int and re.fullmatch("0+", cell.number_format):
            return str(value).zfill(len(cell.number_format))
    return _text(value) or None


def _indexes(table: TableSchema, text: str, errors: list[ValidationError]) -> None:
    for part in re.split(r";|(?<=\))\s*\n", text):
        statement = " ".join(part.upper().split())
        if not statement:
            continue
        match = _INDEX.fullmatch(statement)
        if match:
            kind, name, body = match.groups()
            if not kind:
                if name.startswith("UC_"):
                    kind = "UNIQUE"
                elif name.startswith("IDX_"):
                    kind = "INDEX"
            keys = [key.strip() for key in body.split(",")]
            if kind and all(_KEY.fullmatch(key) for key in keys):
                table.indexes.append(IndexSchema(name, kind == "UNIQUE", keys))
                continue
        errors.append(
            ValidationError(table.sheet_name, "C4", "IDX001", f"Invalid index: {part.strip()}")
        )


def _columns(sheet: Worksheet, table: TableSchema, errors: list[ValidationError]) -> None:
    for number, cells in enumerate(sheet.iter_rows(min_row=7, max_col=6), 7):
        if not any(_text(cell.value) for cell in cells):
            continue
        _, name, comment, type_cell, nullable, default = cells
        data_type = " ".join(_text(type_cell.value).upper().split())
        data_type = re.sub(r"\s*([(),])\s*", r"\1", data_type)
        marker = _text(nullable.value)
        if marker not in ("", "V"):
            errors.append(
                ValidationError(sheet.title, f"E{number}", "COL004", "Expected V or blank")
            )
        if default.data_type in ("e", "f"):
            errors.append(
                ValidationError(
                    sheet.title,
                    f"F{number}",
                    "COL006",
                    "Expected a literal default, not an Excel formula or error",
                )
            )
        table.columns.append(
            ColumnSchema(
                row_number=number,
                name=_text(name.value).upper(),
                comment=_text(comment.value),
                data_type=data_type,
                nullable=marker == "V",
                default_value=_default(default, data_type),
            )
        )


class ExcelSchemaReader:
    def read(self, source: Path) -> SchemaReport:
        if source.suffix.lower() != ".xlsx":
            raise OSError("Input must be an .xlsx file")
        # Limit file-format exception translation to the decoder. Programming
        # errors while interpreting the resulting sheets are internal failures.
        with source.open("rb") as stream:
            try:
                workbook = load_workbook(stream, keep_links=False)
            except (
                BadZipFile,
                InvalidFileException,
                ParseError,
                OSError,
                KeyError,
                IndexError,
                ValueError,
                TypeError,
                OverflowError,
                RuntimeError,
            ) as exc:
                raise OSError(f"Cannot decode Excel workbook: {source}") from exc
        try:
            return self._parse(workbook.worksheets)
        finally:
            workbook.close()

    def _parse(self, sheets: list[Worksheet]) -> SchemaReport:
        report = SchemaReport()
        errors = report.errors
        by_name = {sheet.title.upper(): sheet for sheet in sheets}
        if "INDEX" not in by_name:
            errors.append(ValidationError("index", "", "SCH001", "Missing index worksheet"))
            return report

        catalog = by_name["INDEX"]
        seen: set[str] = set()
        entries = catalog.iter_rows(min_row=2, max_col=5, values_only=True)
        for row, values in enumerate(entries, 2):
            _, name, comment, _, schema = map(_text, values)
            name, schema = name.upper(), schema.upper()
            if not any(map(_text, values)) or name == "INDEX" or name.startswith("REF-"):
                continue
            if not name:
                errors.append(
                    ValidationError(catalog.title, f"B{row}", "SCH003", "Missing table name")
                )
                continue
            if not is_identifier(schema):
                errors.append(
                    ValidationError(
                        catalog.title,
                        f"E{row}",
                        "SCH003",
                        f"Missing or invalid schema name: {schema}",
                    )
                )
            if name in seen:
                errors.append(
                    ValidationError(catalog.title, f"B{row}", "SCH004", f"Duplicate table: {name}")
                )
                continue
            seen.add(name)
            sheet = by_name.get(name)
            if sheet is None:
                errors.append(
                    ValidationError(
                        catalog.title, f"B{row}", "SCH002", f"Missing worksheet: {name}"
                    )
                )
                continue
            declared = _text(sheet["C1"].value).upper()
            if declared != name:
                errors.append(
                    ValidationError(
                        sheet.title,
                        "C1",
                        "SCH004" if declared else "SCH003",
                        f"Expected table name: {name}",
                    )
                )

            table = TableSchema(
                sheet_name=sheet.title,
                schema_name=schema,
                table_name=name,
                comment=_text(sheet["C2"].value) or comment,
                sequence_name=_text(sheet["C3"].value).upper() or f"S_{name}",
            )
            _indexes(table, _text(sheet["C4"].value), errors)
            _columns(sheet, table, errors)
            report.tables.append(table)
        if not seen and not errors:
            errors.append(ValidationError(catalog.title, "B2", "SCH003", "No tables listed"))
        return report
