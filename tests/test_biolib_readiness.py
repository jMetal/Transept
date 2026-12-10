"""BioLib configuration checks must be local and never reveal credentials."""

from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest

from transept import topology_predictor as provider


@pytest.mark.parametrize(
    "installed, configured", [(False, False), (False, True), (True, False), (True, True)]
)
def test_readiness(monkeypatch, installed, configured):
    monkeypatch.setattr(provider.importlib.util, "find_spec", lambda _: True if installed else None)
    monkeypatch.delenv("BIOLIB_TOKEN", raising=False)
    if configured:
        monkeypatch.setenv("BIOLIB_TOKEN", "synthetic-test-value")
    assert provider.biolib_readiness() == (installed, configured)


@pytest.mark.parametrize(
    "status, expected",
    [
        (401, "authentication failed"),
        (403, "denied access"),
        (429, "rate limit"),
        (503, "service unavailable"),
        (None, "client failed"),
    ],
)
def test_safe_remote_errors(status, expected):
    error = RuntimeError("synthetic-secret-do-not-display")
    error.response = SimpleNamespace(status_code=status)
    message = provider.remote_error_message(error)
    assert expected in message
    assert "synthetic-secret-do-not-display" not in message


def test_local_predictor_does_not_require_biolib(monkeypatch):
    monkeypatch.setattr(provider.importlib.util, "find_spec", lambda _: None)
    monkeypatch.delenv("BIOLIB_TOKEN", raising=False)
    monkeypatch.setattr(provider.shutil, "which", lambda _: "/bin/true")
    provider.Predictor("local", command=("true",), model="CPU").check(False)


@pytest.mark.parametrize(
    "status, expected",
    [
        (401, "authentication failed"),
        (403, "denied access"),
        (429, "rate limit"),
        (503, "service unavailable"),
    ],
)
def test_safe_wrapped_sdk_http_errors(status, expected):
    error = RuntimeError("synthetic-secret")
    error.__cause__ = HTTPError(
        "https://example.invalid/?token=synthetic-secret", status, "synthetic-secret", None, None
    )
    diagnostic = provider.remote_error_message(error)
    assert expected in diagnostic
    assert "synthetic-secret" not in diagnostic


def test_safe_sdk_connection_error():
    error = URLError("synthetic-secret")
    diagnostic = provider.remote_error_message(error)
    assert "connection failed" in diagnostic
    assert "synthetic-secret" not in diagnostic
