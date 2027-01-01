from typing import Protocol

from sql_generator.models.schema import TableSchema


class SqlGenerator(Protocol):
    def generate(self, tables: list[TableSchema]) -> str: ...
