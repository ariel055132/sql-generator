"""Exercise the full reader -> validation -> rendering -> publication pipeline."""

from pathlib import Path

import pytest

from sql_generator.generators.oracle import OracleSqlGenerator
from sql_generator.readers.excel_reader import ExcelSchemaReader
from sql_generator.service import SchemaService
from sql_generator.validators.schema_validator import SchemaValidator
from sql_generator.writers.sql_file_writer import SqlFileWriter


@pytest.fixture
def service():
    return SchemaService(
        ExcelSchemaReader(), SchemaValidator(), OracleSqlGenerator(), SqlFileWriter()
    )


def test_other_workbook_with_two_tables(book, save_book, service, tmp_path):
    extra = book.copy_worksheet(book["DEMO"])
    extra.title = "PAYMENT"
    extra["C1"] = "PAYMENT"
    extra["C2"] = None
    extra["C3"] = None
    extra["C4"] = "IDX_PAYMENT ON (CODE, SAVE_DATE DESC);"
    extra.append([7, "SAVE_DATE", "儲存日期", "DATE"])
    extra.append([8, "DETAIL", "明細", "CLOB", "V"])
    extra.append([9, "AMOUNT", "金額", "NUMBER(18,2)", None, 0])
    book["index"].insert_rows(2)
    for cell, value in {"B2": "PAYMENT", "C2": "付款", "E2": "accounting"}.items():
        book["index"][cell] = value
    source = save_book(book)
    output = tmp_path / "output"
    report = service.generate(source, output, False)
    assert report.is_valid()
    folder = output / source.stem
    assert set(folder.iterdir()) == {folder / "PAYMENT.sql", folder / "DEMO.sql"}
    sql = (folder / "PAYMENT.sql").read_text(encoding="utf-8")
    demo = (folder / "DEMO.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE ACCOUNTING.PAYMENT" in sql and "APP.DEMO" not in sql
    assert "CREATE TABLE APP.DEMO" in demo and "ACCOUNTING.PAYMENT" not in demo
    combined = OracleSqlGenerator().generate(report.tables)
    assert sql + "\n" + demo == combined
    assert "CREATE SEQUENCE ACCOUNTING.S_PAYMENT" in sql
    assert "DETAIL CLOB," in sql and "AMOUNT NUMBER(18,2) DEFAULT 0 NOT NULL" in sql
    assert "ON ACCOUNTING.PAYMENT (CODE, SAVE_DATE DESC);" in sql
    assert "CONSTRAINT PK_PAYMENT PRIMARY KEY (LIST_ID)" in sql
    assert "COMMENT ON TABLE ACCOUNTING.PAYMENT IS '付款';" in sql
    assert sql.count("COMMENT ON COLUMN ") == 9 and demo.count("COMMENT ON COLUMN ") == 6
    assert "ref-data" not in sql and "DROP " not in sql and "TRIGGER" not in sql


def test_failed_publish_keeps_old_output(monkeypatch, book, save_book, service, tmp_path):
    source = save_book(book)
    root = tmp_path / "output"
    output = root / source.stem / "DEMO.sql"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"previous")

    def fail(*args):
        raise PermissionError("write blocked")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(PermissionError):
        service.generate(source, root, True)
    assert output.read_bytes() == b"previous"
    assert list(root.rglob("*")) == [output.parent, output]


def test_no_force_publish_race(book, save_book, service, tmp_path, monkeypatch):
    source = save_book(book)
    root = tmp_path / "output"
    output = root / source.stem / "DEMO.sql"
    output.parent.mkdir(parents=True)
    original = OracleSqlGenerator.generate

    def concurrent_write(self, tables):
        output.write_bytes(b"other process")
        return original(self, tables)

    monkeypatch.setattr(OracleSqlGenerator, "generate", concurrent_write)
    with pytest.raises(FileExistsError):
        service.generate(source, root, False)
    assert output.read_bytes() == b"other process"
    assert list(root.rglob("*")) == [output.parent, output]


@pytest.mark.parametrize("value", [" ", " 00 ", " O'Brien "])
def test_literal_spaces_are_data(service, book, save_book, tmp_path, value):
    sheet = book["DEMO"]
    sheet["D12"] = "VARCHAR2(20)"
    sheet["F12"] = value
    output = tmp_path / "out"
    report = service.generate(save_book(book), output, False)
    assert report.is_valid()
    assert report.tables[0].columns[-1].default_value == value
    escaped = value.replace("'", "''")
    assert f"DEFAULT '{escaped}'" in (output / "example" / "DEMO.sql").read_text(encoding="utf-8")


@pytest.mark.parametrize("schema", ["BAD SCHEMA", "TABLE"])
def test_schema_error_points_to_catalog(service, book, save_book, schema):
    book["index"]["E2"] = schema
    report = service.validate(save_book(book))
    assert [(e.sheet_name, e.cell_reference, e.code) for e in report.errors] == [
        ("index", "E2", "SCH003")
    ]


@pytest.mark.parametrize(
    ("cell", "value", "code"),
    [
        ("B10", "select", "COL003"),
        ("D7", "CLOB", "COL006"),
        ("D9", "TIMESTAMP(10)", "COL006"),
        ("D12", "NVARCHAR2(20 BYTE)", "COL006"),
        ("C4", "UC_DUP ON (LIST_ID)", "IDX001"),
        ("C4", "INDEX SELECT ON (CODE)", "IDX001"),
        ("C4", "UC_1 ON (CODE, CREATED_USER_ID); UC_2 ON (CREATED_USER_ID, CODE)", "IDX001"),
        ("C4", "INDEX X1 ON (CODE ASC); INDEX X2 ON (CODE)", "IDX001"),
        ("C4", "UC_1 ON (CODE); IDX_2 ON (CODE)", "IDX001"),
    ],
)
def test_reject_invalid_ddl(service, book, save_book, tmp_path, cell, value, code):
    book["DEMO"][cell] = value
    output = tmp_path / "output"
    report = service.generate(save_book(book), output, False)
    assert ("DEMO", cell, code) in [(e.sheet_name, e.cell_reference, e.code) for e in report.errors]
    assert not output.exists()


@pytest.mark.parametrize("key", ["UC_DATA", "IDX_DATA"])
def test_lob_keys_are_rejected(service, book, save_book, key):
    book["DEMO"]["D12"] = "CLOB"
    book["DEMO"]["C4"] = f"{key} ON (CODE)"
    issues = service.validate(save_book(book)).errors
    assert [(e.cell_reference, e.code) for e in issues] == [("C4", "IDX001")]


@pytest.mark.parametrize("filename", ["..xlsx", "...xlsx"])
def test_workbook_stem_cannot_select_current_or_parent_directory(
    book, save_book, tmp_path, service, filename
):
    source = save_book(book, filename)
    original = source.read_bytes()
    with pytest.raises(OSError) as error:
        service.generate(source, tmp_path / "out", True)
    # pathlib can treat an all-dot stem as part of a suffixless name.
    if source.suffix:
        assert str(error.value) == f"Invalid workbook filename: {source}"
    else:
        assert str(error.value) == "Input must be an .xlsx file"
    assert source.read_bytes() == original
    assert list(tmp_path.iterdir()) == [source]


def test_conflicting_workbook_names_fail_without_writes(book, save_book, tmp_path, service):
    first = save_book(book, "demo.xlsx")
    (tmp_path / "another").mkdir()
    second = save_book(book, "another/DEMO.xlsx")
    with pytest.raises(OSError, match="collision"):
        service.generate_batch([first, second], tmp_path / "out", True)
    assert not (tmp_path / "out").exists()
