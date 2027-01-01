from sql_generator.models.validation import SchemaReport, ValidationError


def test_reports_have_independent_state():
    first, second = SchemaReport(), SchemaReport()
    first.errors.append(ValidationError("index", "B2", "SCH002", "Missing sheet"))
    assert not first.is_valid()
    assert second.is_valid()
    assert first.tables is not second.tables
