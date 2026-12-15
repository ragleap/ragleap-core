from dataclasses import FrozenInstanceError, replace

import pytest

from core.court.expert_statements import CaseExpertStatements, DeclaredExpertStatement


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


def test_case_snapshot_preserves_revisions_and_scopes_projection(statement):
    empty = CaseExpertStatements(statement.case_id)
    first = empty.with_statement(statement)
    revised = replace(statement, statement_as_supplied="  Révision: scope unchanged.  ")
    unrelated = replace(statement, result_sha256="b" * 64)
    latest = first.with_statement(unrelated).with_statement(revised)

    assert not empty.statements
    assert first.statements == (statement,)
    rows = latest.views_for_reviewed_result(statement.case_id, statement.result_sha256)
    assert [row["record"]["statement_as_supplied"] for row in rows] == [
        statement.statement_as_supplied, revised.statement_as_supplied,
    ]
    assert all(row["provenance"] == "operator_declared" and row["ok"] for row in rows)
    assert not any(row["credential_verified"] or row["signature_verified"] for row in rows)
    rows[0]["record"]["expert_name"] = "Changed projection"
    assert latest.views_for_reviewed_result(statement.case_id, statement.result_sha256)[0]["record"][
        "expert_name"
    ] == statement.expert_name


def test_case_snapshot_never_falls_back_to_another_case_or_result(statement):
    other_case = "00000000-0000-4000-8000-000000000002"
    snapshot = CaseExpertStatements(statement.case_id, (statement,))
    for case_id, digest in ((other_case, statement.result_sha256), (statement.case_id, "b" * 64),
                            (statement.case_id, None), (None, statement.result_sha256)):
        assert snapshot.views_for_reviewed_result(case_id, digest) == ()
    with pytest.raises(ValueError, match="statement_case_mismatch"):
        snapshot.with_statement(replace(statement, case_id=other_case))


def test_case_snapshot_rejects_mutable_input_and_invalid_records(statement):
    with pytest.raises(ValueError, match="bad_statements"):
        CaseExpertStatements(statement.case_id, [statement])
    with pytest.raises(ValueError, match="bad_statement"):
        CaseExpertStatements(statement.case_id, ({"ok": True},))
    with pytest.raises(ValueError, match="bad_case_id"):
        CaseExpertStatements("not-a-case-id")
    snapshot = CaseExpertStatements(statement.case_id)
    with pytest.raises(FrozenInstanceError):
        snapshot.statements = (statement,)


def test_case_snapshot_rejects_more_than_a_thousand_declarations(statement):
    with pytest.raises(ValueError, match="bad_statements"):
        CaseExpertStatements(statement.case_id, (statement,) * 1001)
