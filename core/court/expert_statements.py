"""Offline prototype for retaining a declared human expert statement, not an authorization API."""
from dataclasses import asdict, dataclass
from datetime import date
from uuid import UUID

_HEX = "0123456789abcdef"


def _valid_text(value, limit):
    return type(value) is str and 1 <= len(value) <= limit and value.isprintable() and bool(value.strip())


@dataclass(frozen=True, slots=True)
class DeclaredExpertStatement:
    """Use synthetic data until private storage and disclosure controls are reviewed."""

    case_id: str
    result_sha256: str
    expert_name: str
    field: str
    declared_credential: str
    reviewed_scope: str
    statement_as_supplied: str
    signed_date: str

    def __post_init__(self):
        limits = {
            "case_id": 36, "result_sha256": 64, "expert_name": 100, "field": 100,
            "declared_credential": 300, "reviewed_scope": 500, "statement_as_supplied": 2000,
            "signed_date": 10,
        }
        for field, limit in limits.items():
            if not _valid_text(getattr(self, field), limit):
                raise ValueError("bad_" + field)
        if str(UUID(self.case_id)) != self.case_id:
            raise ValueError("bad_case_id")
        if len(self.result_sha256) != 64 or not all(char in _HEX for char in self.result_sha256):
            raise ValueError("bad_result_sha256")
        if date.fromisoformat(self.signed_date).isoformat() != self.signed_date:
            raise ValueError("bad_signed_date")

    def view_for_reviewed_result(self, case_id, result_sha256):
        """Project only against the exact case/result; this never approves disclosure."""
        if type(case_id) is not str or type(result_sha256) is not str:
            return {"ok": False, "error": "review_scope_mismatch"}
        if (case_id, result_sha256) != (self.case_id, self.result_sha256):
            return {"ok": False, "error": "review_scope_mismatch"}
        return {"ok": True, "record": asdict(self), "provenance": "operator_declared",
                "credential_verified": False, "signature_verified": False}
