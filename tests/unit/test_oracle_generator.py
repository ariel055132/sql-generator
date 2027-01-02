from pathlib import Path

from sql_generator.generators.oracle import OracleSqlGenerator
from sql_generator.readers.excel_reader import ExcelSchemaReader
from sql_generator.validators.schema_validator import SchemaValidator


def _render(path):
    report = ExcelSchemaReader().read(path)
    assert report.is_valid() and not SchemaValidator().validate(report.tables)
    return OracleSqlGenerator().generate(report.tables)


def test_full_ddl(book, save_book):
    expected = Path(__file__).parents[1] / "fixtures" / "demo.sql"
    assert _render(save_book(book)) == expected.read_text(encoding="utf-8")


def test_timestamp_precision_preserves_unquoted_function_default(book, save_book):
    sheet = book["DEMO"]
    sheet["D9"] = "TIMESTAMP(9)"
    sheet["F9"] = "current_timestamp"
    sql = _render(save_book(book))
    assert (
        "    CREATED_TIMESTAMP TIMESTAMP(9) DEFAULT CURRENT_TIMESTAMP NOT NULL," in sql.splitlines()
    )


def test_default_values_and_quotes(book, save_book):
    sheet = book["DEMO"]
    sheet["C2"] = "It's 測試"
    sheet["C3"], sheet["C4"] = None, None
    sheet["C12"] = "O'Brien"
    sheet["F12"] = "'s"
    sheet["F7"] = 0
    sheet["F9"] = "sysdate"
    sql = _render(save_book(book))
    assert "CREATE SEQUENCE APP.S_DEMO" in sql
    assert "CREATE INDEX" not in sql and "UNIQUE" not in sql
    assert "PRIMARY KEY (LIST_ID)\n);" in sql
    assert "NUMBER(19,0) DEFAULT 0 NOT NULL" in sql
    assert "CODE VARCHAR2(2) DEFAULT '''s'," in sql
    assert sql.count("DEFAULT SYSDATE NOT NULL") == 2
    assert "IS 'It''s 測試';" in sql
    assert "IS 'O''Brien';" in sql


def test_multiple_keys_and_prefixes(book, save_book):
    book["DEMO"]["C4"] = (
        "UC_1 ON (CODE); Unique UC_2 ON (UPDATED_USER_ID, CREATED_TIMESTAMP);\n"
        "idx_1 on (code asc, updated_timestamp desc);INDEX X2 ON(CREATED_USER_ID)"
    )
    sql = _render(save_book(book))
    assert (
        "CONSTRAINT UC_1 UNIQUE (CODE),\n    CONSTRAINT UC_2 UNIQUE (UPDATED_USER_ID, CREATED_TIMESTAMP)\n);"
        in sql
    )
    assert "CREATE INDEX APP.IDX_1\n    ON APP.DEMO (CODE ASC, UPDATED_TIMESTAMP DESC);" in sql
    assert "CREATE INDEX APP.X2\n    ON APP.DEMO (CREATED_USER_ID);" in sql


def test_sequence_never_cycles_independently_of_fixture(book, save_book):
    sql = _render(save_book(book))
    sequence = sql.split("CREATE SEQUENCE APP.S_DEMO", 1)[1].split(";", 1)[0]
    assert sequence.split() == ["START", "WITH", "1", "INCREMENT", "BY", "1", "NOCYCLE"]
