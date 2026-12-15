"""Every benchmark job error keeps a short allowlisted reason, never the exception text."""

import pytest

from agentjury.benchmark import _safe_error
from agentjury.judges.base import OpinionSchemaError
from agentjury.judges.compatible import _sanitized_error


@pytest.mark.parametrize(("exc", "expected"), [
    (ValueError("Judge finding evidence failed validation (initial opinion); review unavailable."),
     "ValueError (evidence invalid)"),
    (ValueError("Judge returned unreadable JSON after JSON retry."), "ValueError (unreadable JSON)"),
    (ValueError("Judge returned unreadable JSON."), "ValueError (unreadable JSON)"),
    (OpinionSchemaError("Judge opinion schema invalid; review unavailable."),
     "OpinionSchemaError (schema invalid)"),
    (ValueError("model mismatch"), "ValueError (model mismatch)"),
    (ValueError("incomplete chat message"), "ValueError (incomplete reply)"),
    (ValueError("invalid chat completion"), "ValueError (invalid response)"),
    (ValueError("invalid response"), "ValueError (invalid response)"),
    (TimeoutError("anything"), "TimeoutError (timeout)"),
    (RuntimeError("request timed out"), "RuntimeError (timeout)"),
])
def test_known_messages_map_to_fixed_reasons(exc, expected):
    assert _safe_error(exc) == expected


def test_schema_error_subclass_wins_over_message():
    assert _safe_error(OpinionSchemaError("PRIVATE")) == "OpinionSchemaError (schema invalid)"


def test_sanitized_transport_timeout_maps_to_timeout():
    exc = _sanitized_error("openrouter", "vendor/model", TimeoutError("PRIVATE"))
    assert _safe_error(exc) == "RuntimeError (timeout)"


def test_unknown_message_gets_fixed_fallback_and_is_not_recorded():
    secret = "sk-or-v1-PRIVATE case text: def add(a, b): return a - b"
    assert _safe_error(ValueError(secret)) == "ValueError (other)"
    assert _safe_error(RuntimeError(secret)) == "RuntimeError (other)"
    assert _safe_error(KeyError(secret)) == "KeyError (other)"


def test_reason_never_echoes_surrounding_text():
    exc = ValueError("PRIVATE-CASE-TEXT evidence failed validation PRIVATE-KEY")
    recorded = _safe_error(exc)
    assert recorded == "ValueError (evidence invalid)"
    assert "PRIVATE" not in recorded


def test_http_status_is_kept_before_fallback():
    assert _safe_error(RuntimeError("openrouter model vendor/model: HTTPError, HTTP 429")) == "RuntimeError HTTP 429 (other)"


def test_http_status_attribute_and_reason_combine():
    exc = ValueError("Judge returned unreadable JSON.")
    exc.status_code = 502
    assert _safe_error(exc) == "ValueError HTTP 502 (unreadable JSON)"


def test_sanitized_http_error_keeps_status_and_fallback():
    class Boom(Exception):
        code = 404
    exc = _sanitized_error("openrouter", "vendor/model", Boom("PRIVATE"))
    recorded = _safe_error(exc)
    assert recorded == "RuntimeError HTTP 404 (other)"
    assert "PRIVATE" not in recorded and "vendor/model" not in recorded


def test_evidence_failures_keep_the_failed_check_but_no_case_text():
    exc = ValueError(
        "Judge finding evidence failed validation (initial opinion); review unavailable. "
        "Failed: finding 1 of 3 (blocking): output excerpt not found in its source (120 chars); "
        "finding 2 of 3 (major): basis excerpt (reviewer_rule) too long (300 chars, limit 240); "
        "finding 3 of 3 (minor): no evidence given."
    )
    assert _safe_error(exc) == (
        "ValueError (evidence invalid: blocking output excerpt not found in its source; "
        "major basis excerpt (reviewer_rule) too long; minor no evidence given)"
    )


def test_evidence_detail_lists_at_most_three_checks():
    part = "finding 1 of 5 (major): output excerpt empty"
    exc = ValueError("evidence failed validation (initial opinion). Failed: " + "; ".join([part] * 5))
    assert _safe_error(exc).endswith("; major output excerpt empty; 2 more)")


def test_evidence_detail_ignores_unknown_wording():
    exc = ValueError("evidence failed validation. Failed: finding 1 of 1 (major): PRIVATE-CASE-TEXT")
    assert _safe_error(exc) == "ValueError (evidence invalid)"


def test_revise_without_findings_is_named():
    exc = ValueError("Judge finding evidence failed validation (initial opinion); review unavailable. "
                     "A revise vote came with no findings.")
    assert _safe_error(exc) == "ValueError (evidence invalid: revise vote without findings)"
