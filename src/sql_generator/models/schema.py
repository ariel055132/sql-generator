"""Normalized workbook definitions, including source coordinates for diagnostics."""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class ColumnSchema:
    row_number: int
    name: str
    comment: str
    data_type: str
    nullable: bool
    default_value: str | None


@dataclass(frozen=True, slots=True)
class IndexSchema:
    name: str
    unique: bool
    columns: list[str]


@dataclass(slots=True)
class TableSchema:
    sheet_name: str
    schema_name: str
    table_name: str
    comment: str
    sequence_name: str
    primary_key: str = "LIST_ID"
    columns: list[ColumnSchema] = field(default_factory=list)
    indexes: list[IndexSchema] = field(default_factory=list)
