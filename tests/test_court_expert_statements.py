from dataclasses import FrozenInstanceError, replace

import pytest

from core.court.expert_statements import DeclaredExpertStatement


@pytest.fixture()
def statement():
    return DeclaredExpertStatement(
        case_id="00000000-0000-4000-8000-000000000001",
        result_sha256="a" * 64, expert_name="Synthetic Reviewer", field="Synthetic field",
        declared_credential="Synthetic declaration", reviewed_scope="Synthetic result sample",
        statement_as_supplied="  Reviewed only the supplied calculation.  ", signed_date="2026-01-01",
    )


def test_operator_declaration_verbatim_but_not_verified(statement):
    result = statement.view_for_reviewed_result(statement.case_id, statement.result_sha256)
    assert result["ok"] and result["provenance"] == "operator_declared"
    assert result["record"]["statement_as_supplied"] == "  Reviewed only the supplied calculation.  "
    assert not result["credential_verified"] and not result["signature_verified"]
    result["record"]["expert_name"] = "Changed copy"
    assert statement.expert_name == "Synthetic Reviewer"
    with pytest.raises(FrozenInstanceError):
        statement.expert_name = "Overwrite"


def test_scope_does_not_match_different_result_or_case(statement):
    assert not statement.view_for_reviewed_result(statement.case_id, "b" * 64)["ok"]
    assert not statement.view_for_reviewed_result("00000000-0000-4000-8000-000000000002", statement.result_sha256)["ok"]
    assert not statement.view_for_reviewed_result(None, statement.result_sha256)["ok"]


@pytest.mark.parametrize("field,bad", [
    ("case_id", "not-a-uuid"), ("expert_name", " "), ("field", None),
    ("reviewed_scope", "x" * 501), ("statement_as_supplied", "injected\nline"),
    ("signed_date", "2026-02-30"), ("result_sha256", "A" * 64),
])
def test_invalid_record_refused(statement, field, bad):
    with pytest.raises(ValueError):
        replace(statement, **{field: bad})
