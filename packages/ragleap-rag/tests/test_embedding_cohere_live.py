"""Explicitly opt-in first-party Cohere verification (Refs #395).

Use this file alone with pytest -q -s from packages/ragleap-rag. The default
run is offline. Only an operator choosing a real, permitted first-party
account and an explicit model/dimensions should set RAGLEAP_COHERE_LIVE=1,
RAGLEAP_COHERE_LIVE_TOKEN, RAGLEAP_COHERE_LIVE_MODEL and
RAGLEAP_COHERE_LIVE_DIMENSIONS for that run. Use a private environment and
check the account's applicable limits/costs first. Never paste the token or
full vectors in a result report. The trial/paid account decision belongs to
the operator; this live test is disabled in CI even if opted in and never
uses real customer data.

The separate token variable deliberately avoids conftest's clearing of
ambient *_API_KEY variables. There is no fallback to an app's credentials,
a gateway, or a local fake. The live check submits three invented strings
in two requests and refuses redirects. No live results are claimed here.
"""
import json
import math
import os
import time

import pytest
import requests

from ragleap.embedding import EmbeddingConfig, EmbeddingService

pytestmark = pytest.mark.no_database
_HOST = "https://api.cohere.ai/v1"
_ENDPOINT = _HOST + "/embed"
_TEXT = "Synthetic embedding verification sentence."
_BATCH = ["Synthetic test record one.", "Synthetic test record two."]

# conftest's autouse fixture replaces these two PUBLIC methods, even for
# tests marked as live. Capture the originals before fixtures run.
_REAL_EMBED_TEXT = EmbeddingService.embed_text
_REAL_EMBED_BATCH = EmbeddingService.embed_batch


def _check_vector(vector, dimensions):
    assert isinstance(vector, list) and len(vector) == dimensions, "unexpected embedding dimensions"
    assert all(type(v) in (int, float) and math.isfinite(v) for v in vector), "non-finite/non-numeric embedding"
    assert any(v != 0 for v in vector), "all-zero embedding"


def _verify(monkeypatch, token, model, dimensions):
    monkeypatch.setattr(EmbeddingService, "embed_text", _REAL_EMBED_TEXT)
    monkeypatch.setattr(EmbeddingService, "embed_batch", _REAL_EMBED_BATCH)
    service = EmbeddingService(EmbeddingConfig(
        provider="cohere", api_key=token, model=model, dimensions=dimensions,
        base_url=_HOST,
    ))
    post = requests.post
    observed = []

    def first_party_post(url, **kwargs):
        # The real client still creates the request; this verification-only
        # guard makes the endpoint/redirect condition independently checkable.
        if url != _ENDPOINT or "allow_redirects" in kwargs:
            pytest.fail("unexpected Cohere request endpoint or options")
        response = post(url, allow_redirects=False, **kwargs)
        if response.url != _ENDPOINT or response.history or 300 <= response.status_code < 400:
            pytest.fail("first-party endpoint not independently verified")
        observed.append(response.status_code)
        return response

    monkeypatch.setattr(requests, "post", first_party_post)
    started = time.monotonic()
    single = service.embed_text(_TEXT)
    _check_vector(single, dimensions)
    batch = service.embed_batch(list(_BATCH))
    elapsed = time.monotonic() - started

    assert isinstance(batch, list) and len(batch) == len(_BATCH), "unexpected embedding batch size"
    for vector in batch:
        _check_vector(vector, dimensions)
    assert len(observed) == 2 and all(200 <= status < 300 for status in observed)
    return {
        "endpoint": _ENDPOINT, "model": model, "requests": len(observed),
        "http_statuses": observed, "vector_count": 1 + len(batch),
        "dimensions": dimensions, "all_finite": True, "no_all_zero_vectors": True,
        "elapsed_seconds": round(elapsed, 3),
    }


class _SyntheticResponse:
    def __init__(self, texts, status=200, url=_ENDPOINT, history=()):
        self.url = url
        self.history = list(history)
        self.status_code = status
        self._texts = texts

    def raise_for_status(self):
        if self.status_code != 200:
            raise requests.HTTPError("synthetic error")

    def json(self):
        return {"embeddings": [[float(i + 1), 0.0, -0.1] for i, _ in enumerate(self._texts)]}


def test_cohere_first_party_verification_uses_actual_public_dispatch(monkeypatch):
    """Offline guard: prove the harness does not pass via the fake embedder."""
    calls = []

    def fake_post(url, **kwargs):
        assert url == _ENDPOINT
        assert kwargs["allow_redirects"] is False
        assert kwargs["timeout"] == 30
        assert kwargs["headers"]["Authorization"] == "Bearer example-test-token"
        body = kwargs["json"]
        assert body["model"] == "example-test-model"
        assert body["input_type"] == "search_document"
        calls.append(body["texts"])
        return _SyntheticResponse(body["texts"])

    monkeypatch.setattr(requests, "post", fake_post)
    report = _verify(monkeypatch, "example-test-token", "example-test-model", 3)
    assert calls == [[_TEXT], _BATCH]
    assert report["vector_count"] == 3
    assert report["http_statuses"] == [200, 200]


@pytest.mark.parametrize("status,url,history", [
    (302, _ENDPOINT, ()),
    (200, "https://gateway.example.com/v1/embed", ()),
    (200, _ENDPOINT, ("redirect",)),
])
def test_cohere_verification_refuses_non_first_party_response(monkeypatch, status, url, history):
    calls = []

    def fake_post(request_url, **kwargs):
        assert request_url == _ENDPOINT
        assert kwargs["allow_redirects"] is False
        calls.append(request_url)
        return _SyntheticResponse([_TEXT], status, url, history)

    monkeypatch.setattr(requests, "post", fake_post)
    with pytest.raises(pytest.fail.Exception, match="first-party endpoint not independently verified"):
        _verify(monkeypatch, "example-test-token", "example-test-model", 3)
    assert calls == [_ENDPOINT]


def test_cohere_verification_stops_after_first_failed_call(monkeypatch):
    calls = []

    def fake_post(url, **kwargs):
        calls.append(url)
        return _SyntheticResponse([_TEXT], status=401)

    monkeypatch.setattr(requests, "post", fake_post)
    with pytest.raises(AssertionError, match="unexpected embedding dimensions"):
        _verify(monkeypatch, "example-test-token", "example-test-model", 3)
    assert calls == [_ENDPOINT]


@pytest.mark.parametrize("vector", [None, [], [0.0, 0.0, 0.0], [0.1, float("nan"), 3.0],
                                      [0.1, float("inf"), 3.0], [True, 2.0, 3.0]])
def test_cohere_validation_does_not_accept_invalid_vector(vector):
    with pytest.raises(AssertionError):
        _check_vector(vector, 3)


@pytest.mark.skipif(
    os.environ.get("RAGLEAP_COHERE_LIVE") != "1"
    or bool(os.environ.get("CI"))
    or bool(os.environ.get("GITHUB_ACTIONS")),
    reason="first-party Cohere test requires explicit operator opt-in outside CI",
)
def test_cohere_live_first_party(monkeypatch):
    # Read only after pytest's explicit live gate, never at module import.
    token = os.environ.get("RAGLEAP_COHERE_LIVE_TOKEN")
    model = os.environ.get("RAGLEAP_COHERE_LIVE_MODEL")
    raw_dimensions = os.environ.get("RAGLEAP_COHERE_LIVE_DIMENSIONS", "")
    if not token or not model or not raw_dimensions.isascii() or not raw_dimensions.isdigit() or len(raw_dimensions) > 6:
        pytest.fail("live test requires a test-account token, model and positive explicit dimensions")
    dimensions = int(raw_dimensions)
    if dimensions <= 0:
        pytest.fail("live test requires positive explicit dimensions")
    report = _verify(monkeypatch, token, model, dimensions)
    print("Cohere first-party live evidence:", json.dumps(report, sort_keys=True))
