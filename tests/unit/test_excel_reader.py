import pytest

from sql_generator.readers.excel_reader import ExcelSchemaReader


def test_read_uses_catalog_and_preserves_order(book, save_book):
    copy = book.copy_worksheet(book["DEMO"])
    copy.title = "EXTRA"
    copy["C1"], copy["C3"], copy["C4"] = "EXTRA", None, None
    sheet = book["index"]
    sheet.insert_rows(2)
    sheet["B2"], sheet["E2"] = "EXTRA", "OTHER"
    sheet.append([None, "ref-data"])
    book.create_sheet("ignored")
    report = ExcelSchemaReader().read(save_book(book))
    assert report.is_valid()
    first, second = report.tables
    assert (first.table_name, first.schema_name, first.sequence_name) == (
        "EXTRA",
        "OTHER",
        "S_EXTRA",
    )
    assert not first.indexes
    assert second.columns[0].name == "LIST_ID"
    assert second.columns[0].data_type == "NUMBER(19,0)"
    assert second.columns[-1].default_value == "00"
    assert second.indexes[0].columns == ["CODE", "CREATED_TIMESTAMP DESC"]
    assert second.indexes[1].unique


@pytest.mark.parametrize(
    ("sheet", "cell", "value", "code"),
    [
        ("index", "B2", "MISSING", "SCH002"),
        ("index", "E2", None, "SCH003"),
        ("index", "B2", None, "SCH003"),
        ("DEMO", "C1", "WRONG", "SCH004"),
        ("DEMO", "C1", None, "SCH003"),
        ("DEMO", "C4", "BAD ON (CODE)", "IDX001"),
        ("DEMO", "C4", "INDEX X ON (CODE,)", "IDX001"),
        ("DEMO", "C4", "INDEX X ON (CODE);DROP TABLE X", "IDX001"),
        ("DEMO", "E8", "Y", "COL004"),
        ("DEMO", "F12", "=A1", "COL006"),
    ],
)
def test_diagnostics(book, save_book, sheet, cell, value, code):
    book[sheet][cell] = value
    report = ExcelSchemaReader().read(save_book(book))
    assert (sheet, cell, code) in {(e.sheet_name, e.cell_reference, e.code) for e in report.errors}


def test_missing_catalog(book, save_book):
    del book["index"]
    report = ExcelSchemaReader().read(save_book(book))
    assert [e.code for e in report.errors] == ["SCH001"]


def test_empty_catalog(book, save_book):
    book["index"].delete_rows(2)
    assert ExcelSchemaReader().read(save_book(book)).errors[0].code == "SCH003"


def test_duplicate_entry(book, save_book):
    book["index"].append([None, " demo ", None, None, "APP"])
    assert ExcelSchemaReader().read(save_book(book)).errors[0].code == "SCH004"


def test_formatted_default_and_blank_rows(book, save_book):
    sheet = book["DEMO"]
    sheet["F12"] = 0
    sheet["F12"].number_format = "00"
    sheet["B40"].number_format = "@"
    table = ExcelSchemaReader().read(save_book(book)).tables[0]
    assert len(table.columns) == 6
    assert table.columns[-1].default_value == "00"
