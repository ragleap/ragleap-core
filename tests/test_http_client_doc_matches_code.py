"""
docs/http-client.md must not contradict the code it documents. It once said the client had "no callers yet" while a dozen modules sent through it
(found by an outside reviewer's reading of the v0.14.2 documentation, 2026-12-20). Two pins: the intro never claims there are no callers, and every
module that may import core.http_client (the ALLOWED_USERS tripwire) is named in the document.
"""
import pathlib
import re

from tests import test_http_client as thc

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs" / "http-client.md").read_text(encoding="utf-8")


def test_the_intro_does_not_claim_the_client_has_no_callers():
    low = re.sub(r"\s+", " ", DOC.lower())
    for phrase in ("no callers yet", "nothing in the product uses it", "has no callers"):
        assert phrase not in low, phrase


def test_every_module_that_may_use_the_client_is_named_in_the_document():
    users = list(thc.ALLOWED_USERS)
    assert users, "the tripwire list is empty: this test would pass for the wrong reason"
    missing = [f for f in users if f not in DOC]
    assert not missing, f"docs/http-client.md does not mention: {missing}"
