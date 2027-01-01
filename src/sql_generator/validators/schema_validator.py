"""Whole-workbook checks shared by validate and generate."""

import re

from sql_generator.models.schema import ColumnSchema, TableSchema
from sql_generator.models.validation import ValidationError
from sql_generator.validators.identifiers import is_identifier

_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _supported_type(sql_type: str) -> bool:
    if sql_type in {"NUMBER", "DATE", "CLOB", "TIMESTAMP"}:
        return True
    if re.fullmatch(r"TIMESTAMP\([0-9]\)", sql_type):
        return True
    if match := re.fullmatch(r"NUMBER\(([0-9]{1,2})(?:,(-?[0-9]{1,3}))?\)", sql_type):
        precision, scale = match.groups()
        return 1 <= int(precision) <= 38 and -84 <= int(scale or "0") <= 127
    if match := re.fullmatch(r"(N?VARCHAR2|N?CHAR)\(([0-9]{1,4})( BYTE| CHAR)?\)", sql_type):
        kind, length, unit = match.groups()
        if kind.startswith("N") and unit:
            return False
        return 1 <= int(length) <= (4000 if "VARCHAR2" in kind else 2000)
    return False


def _supported_default(column: ColumnSchema) -> bool:
    value = column.default_value
    if value is None:
        return True
    if column.data_type.startswith("NUMBER"):
        return _DECIMAL.fullmatch(value) is not None
    if column.data_type.startswith(("DATE", "TIMESTAMP")):
        return value.upper() in {"SYSDATE", "SYSTIMESTAMP", "CURRENT_TIMESTAMP", "CURRENT_DATE"}
    # Character and CLOB defaults are rendered as escaped string literals.
    return True


class SchemaValidator:
    _required_columns = frozenset(
        {"LIST_ID", "CREATED_USER_ID", "UPDATED_USER_ID", "CREATED_TIMESTAMP", "UPDATED_TIMESTAMP"}
    )

    def validate(self, tables: list[TableSchema]) -> list[ValidationError]:
        errors: list[ValidationError] = []
        sequences: set[tuple[str, str]] = set()
        # Include generated PK names: a PK/unique constraint also needs an index.
        index_names: set[tuple[str, str]] = set()
        table_names = {(t.schema_name, t.table_name) for t in tables}

        for table in tables:
            sheet, schema, name = table.sheet_name, table.schema_name, table.table_name
            if not is_identifier(name):
                errors.append(ValidationError(sheet, "C1", "SCH003", f"Invalid table name: {name}"))

            expected_sequence = f"S_{name}"
            sequence_key = (schema, table.sequence_name)
            if table.sequence_name != expected_sequence:
                errors.append(
                    ValidationError(
                        sheet, "C3", "SEQ001", f"Expected sequence name: {expected_sequence}"
                    )
                )
            if sequence_key in sequences or sequence_key in table_names:
                errors.append(
                    ValidationError(
                        sheet, "C3", "SEQ002", f"Object name conflict: {table.sequence_name}"
                    )
                )
            sequences.add(sequence_key)

            names = self._check_columns(table, errors)
            self._check_indexes(table, names, index_names, errors)
        return errors

    def _check_indexes(
        self,
        table: TableSchema,
        names: set[str],
        index_names: set[tuple[str, str]],
        errors: list[ValidationError],
    ) -> None:
        sheet = table.sheet_name
        primary_key = (table.schema_name, f"PK_{table.table_name}")
        if primary_key in index_names:
            errors.append(
                ValidationError(sheet, "C1", "IDX003", f"Duplicate name: {primary_key[1]}")
            )
        index_names.add(primary_key)
        lobs = {c.name for c in table.columns if c.data_type == "CLOB"}
        # Unique constraints compare sets, while index order and direction matter.
        unique_keys = {frozenset([table.primary_key])}
        indexed = {(table.primary_key,)}
        for index in table.indexes:
            key = (table.schema_name, index.name)
            if not is_identifier(index.name):
                errors.append(
                    ValidationError(sheet, "C4", "IDX001", f"Invalid identifier: {index.name}")
                )
            if key in index_names:
                errors.append(
                    ValidationError(sheet, "C4", "IDX003", f"Duplicate name: {index.name}")
                )
            index_names.add(key)
            seen: set[str] = set()
            for term in index.columns:
                column, _, order = term.partition(" ")
                if column not in names:
                    errors.append(
                        ValidationError(
                            sheet,
                            "C4",
                            "IDX002",
                            f"{index.name} references unknown column: {column}",
                        )
                    )
                if column in lobs or column in seen or (index.unique and order):
                    errors.append(
                        ValidationError(
                            sheet, "C4", "IDX001", f"Invalid key in {index.name}: {term}"
                        )
                    )
                seen.add(column)
            terms = tuple(term.removesuffix(" ASC") for term in index.columns)
            if terms in indexed or (index.unique and frozenset(seen) in unique_keys):
                errors.append(
                    ValidationError(
                        sheet, "C4", "IDX001", f"Duplicate key definition: {index.name}"
                    )
                )
            indexed.add(terms)
            if index.unique:
                unique_keys.add(frozenset(seen))

    def _check_columns(self, table: TableSchema, errors: list[ValidationError]) -> set[str]:
        names: set[str] = set()
        sheet = table.sheet_name
        for column in table.columns:
            row, name = column.row_number, column.name
            if not is_identifier(name):
                errors.append(
                    ValidationError(
                        sheet, f"B{row}", "COL003", f"Missing or invalid column name: {name}"
                    )
                )
            elif name in names:
                errors.append(
                    ValidationError(sheet, f"B{row}", "COL002", f"Duplicate column: {name}")
                )
            names.add(name)
            if name == table.primary_key and column.nullable:
                errors.append(
                    ValidationError(sheet, f"E{row}", "COL005", f"{name} cannot be nullable")
                )
            if not column.data_type:
                errors.append(ValidationError(sheet, f"D{row}", "COL003", "Missing column type"))
            elif name == table.primary_key and column.data_type == "CLOB":
                errors.append(
                    ValidationError(sheet, f"D{row}", "COL006", "CLOB cannot be a primary key")
                )
            elif not _supported_type(column.data_type):
                errors.append(
                    ValidationError(
                        sheet, f"D{row}", "COL006", f"Unsupported type: {column.data_type}"
                    )
                )
            elif not _supported_default(column):
                errors.append(
                    ValidationError(
                        sheet, f"F{row}", "COL006", f"Invalid default for {column.data_type}"
                    )
                )
        for name in sorted(self._required_columns - names):
            errors.append(ValidationError(sheet, "", "COL001", f"Missing required column: {name}"))
        return names
