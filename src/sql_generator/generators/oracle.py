"""Render validated models. Only numbers and approved date/time functions are unquoted."""

from jinja2 import Environment, PackageLoader, StrictUndefined

from sql_generator.generators.base import SqlGenerator
from sql_generator.models.schema import ColumnSchema, TableSchema


def _literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _column_definition(column: ColumnSchema) -> str:
    parts = [column.name, column.data_type]
    value = column.default_value
    if value is not None:
        if column.data_type.startswith(("NUMBER", "DATE", "TIMESTAMP")):
            value = value.upper()
        else:
            value = _literal(value)
        parts.extend(("DEFAULT", value))
    if not column.nullable:
        parts.append("NOT NULL")
    return " ".join(parts)


class OracleSqlGenerator(SqlGenerator):
    def __init__(self) -> None:
        env = Environment(
            loader=PackageLoader("sql_generator", "templates"),
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
            autoescape=False,
        )
        env.filters.update(literal=_literal, definition=_column_definition)
        self._template = env.get_template("oracle.sql.j2")

    def generate(self, tables: list[TableSchema]) -> str:
        statements = [self._template.render(table=table).rstrip() for table in tables]
        return "\n\n".join(statements) + "\n"
