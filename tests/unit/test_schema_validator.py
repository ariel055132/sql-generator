import pytest

from sql_generator.readers.excel_reader import ExcelSchemaReader
from sql_generator.validators.schema_validator import SchemaValidator


def _errors(path):
    report = ExcelSchemaReader().read(path)
    return report.errors + SchemaValidator().validate(report.tables)


@pytest.mark.parametrize(
    ("row", "name"),
    [
        (7, "LIST_ID"),
        (8, "CREATED_USER_ID"),
        (9, "CREATED_TIMESTAMP"),
        (10, "UPDATED_USER_ID"),
        (11, "UPDATED_TIMESTAMP"),
    ],
)
def test_all_required(book, save_book, row, name):
    book["DEMO"].delete_rows(row)
    issues = _errors(save_book(book))
    assert any(e.code == "COL001" and name in e.message and e.sheet_name == "DEMO" for e in issues)


@pytest.mark.parametrize(
    ("cell", "value", "code"),
    [
        ("B8", "list_id", "COL002"),
        ("B8", "  LIST_ID  ", "COL002"),
        ("B8", None, "COL003"),
        ("B9", "not a name", "COL003"),
        ("D7", None, "COL003"),
        ("D8", "VARCHAR2(0)", "COL006"),
        ("D8", "NUMBER(39,0)", "COL006"),
        ("D9", "TIMESTAMP(10)", "COL006"),
        ("D12", "NVARCHAR2(20 BYTE)", "COL006"),
        ("D8", "TEXT", "COL006"),
        ("D8", "DATE DEFAULT NULL", "COL006"),
        ("F7", "0); DROP TABLE demo", "COL006"),
        ("F9", "garbage", "COL006"),
        ("E7", "V", "COL005"),
        ("C3", "S_WRONG", "SEQ001"),
        ("C4", "IDX_BAD ON (NO_SUCH_COL)", "IDX002"),
        ("C4", "UNIQUE UC_BAD ON (CODE DESC)", "IDX001"),
        ("C4", "INDEX IDX_BAD ON (CODE,CODE)", "IDX001"),
        ("C4", "INDEX PK_DEMO ON (CODE)", "IDX003"),
        ("C4", "INDEX DUP ON (CODE); UNIQUE DUP ON (UPDATED_USER_ID)", "IDX003"),
    ],
)
def test_invalid_schema(book, save_book, cell, value, code):
    book["DEMO"][cell] = value
    issues = _errors(save_book(book))
    assert (cell, code) in [(e.cell_reference, e.code) for e in issues]


def test_character_length_units_depend_on_type(book, save_book):
    sheet = book["DEMO"]
    sheet["D8"] = "NVARCHAR2(20)"
    sheet["D12"] = "VARCHAR2(20 BYTE)"
    assert not _errors(save_book(book))


def test_reserved_table_name_even_when_catalog_and_sheet_agree(book, save_book):
    sheet = book["DEMO"]
    sheet.title = "SELECT"
    book["index"]["B2"] = sheet["C1"] = "SELECT"
    sheet["C3"] = None
    issues = _errors(save_book(book))
    assert [(e.sheet_name, e.cell_reference, e.code) for e in issues] == [
        ("SELECT", "C1", "SCH003")
    ]


def test_index_name_collides_with_later_primary_key_in_same_schema(book, save_book):
    extra = book.copy_worksheet(book["DEMO"])
    extra.title = "EXTRA"
    extra["C1"] = "EXTRA"
    extra["C3"] = extra["C4"] = None
    book["index"].append([None, "EXTRA", None, None, "APP"])
    book["DEMO"]["C4"] = "INDEX PK_EXTRA ON (CODE)"
    issues = _errors(save_book(book))
    assert [(e.sheet_name, e.cell_reference, e.code) for e in issues] == [("EXTRA", "C1", "IDX003")]
    assert "PK_EXTRA" in issues[0].message


def test_scope_and_multiple_errors(book, save_book):
    extra = book.copy_worksheet(book["DEMO"])
    extra.title = "EXTRA"
    extra["C1"] = "EXTRA"
    book["index"].append([None, "EXTRA", None, None, "APP"])
    extra.delete_rows(10, 2)
    book["DEMO"]["E7"] = "V"
    issues = _errors(save_book(book))
    assert [e.code for e in issues].count("COL001") == 2
    assert {"COL005", "SEQ001", "SEQ002", "IDX003"} <= {e.code for e in issues}
    assert {e.sheet_name for e in issues} == {"DEMO", "EXTRA"}


def test_different_order_and_numeric_zero(book, save_book):
    sheet = book["DEMO"]
    sheet.move_range("A7:F7", rows=6)
    sheet["F13"] = 0
    assert not _errors(save_book(book))
