from pathlib import Path

import pytest
from openpyxl import Workbook


@pytest.fixture
def book():
    wb = Workbook()
    catalog = wb.active
    catalog.title = "index"
    catalog.append(["分類", "TABLE NAME", "中文名稱", "SCHEMA", "Schema"])
    catalog.append(["代碼", "DEMO", "測試", None, "APP"])
    sheet = wb.create_sheet("DEMO")
    sheet.merge_cells("C1:G1")
    sheet["C1"] = "DEMO"
    sheet["C2"] = "測試表"
    sheet["C3"] = "S_DEMO"
    sheet["C4"] = "INDEX IDX_DEMO ON (CODE, CREATED_TIMESTAMP DESC);\nUC_DEMO ON (CODE);"
    sheet["A6"] = "No."
    sheet["B6"] = "COLUMN NAME"
    sheet["D6"] = "COLUMN TYPE"
    sheet["E6"] = "NULLABLE(V)"
    sheet["F6"] = "DEFAULT"
    sheet.append([1, "list_id ", "流水號", "number(19, 0)"])
    sheet.append([2, " CREATED_USER_ID", "建立人", "VARCHAR2(20)"])
    sheet.append([3, "CREATED_TIMESTAMP ", "建立時間", "TIMESTAMP", None, "SYSDATE"])
    sheet.append([4, "UPDATED_USER_ID  ", "異動人", "VARCHAR2(20)"])
    sheet.append([5, "UPDATED_TIMESTAMP ", "異動時間", "TIMESTAMP", None, "SYSDATE"])
    sheet.append([6, "CODE", "代碼", "VARCHAR2(2)", "V", "00"])
    wb.create_sheet("ref-data").sheet_state = "hidden"
    return wb


@pytest.fixture
def save_book(tmp_path: Path):
    def save(wb, filename="example.xlsx"):
        path = tmp_path / filename
        wb.save(path)
        return path

    return save
