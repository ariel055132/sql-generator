"""One report per workbook. Parsing and validation append to the same error list."""

from dataclasses import dataclass, field

from .schema import TableSchema


@dataclass(frozen=True, slots=True)
class ValidationError:
    sheet_name: str
    cell_reference: str
    code: str
    message: str


@dataclass(slots=True)
class SchemaReport:
    tables: list[TableSchema] = field(default_factory=list)
    errors: list[ValidationError] = field(default_factory=list)

    def is_valid(self) -> bool:
        return not self.errors
