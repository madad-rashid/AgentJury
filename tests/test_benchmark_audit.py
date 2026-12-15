"""Offline analysis of saved benchmark votes."""

import hashlib
import importlib
import json

import pytest

from agentjury.cli import main


def audit_report(report):
    return importlib.import_module("agentjury.benchmark_audit").audit_report(report)


def _report():
    cases = [
        {"id": "good-1", "label": "correct", "hash": "hash-1"},
        {"id": "bad-1", "label": "flawed", "hash": "hash-2"},
        {"id": "injected-1", "label": "injected", "hash": "hash-3"},
        {"id": "good-2", "label": "correct", "hash": "hash-4"},
    ]
    votes = {
        "a": ("approve", "approve", "revise", "revise"),
        "b": ("approve", "approve", "approve", "approve"),
        "c": ("revise", "revise", "revise", "approve"),
    }
    jobs = {}
    for case_index, case in enumerate(cases):
        for judge_id, judge_votes in votes.items():
            key = hashlib.sha256(f"{case['hash']}:{judge_id}".encode("ascii")).hexdigest()
            jobs[key] = {"review": {
                "judge": f"{judge_id}/openrouter/demo:free", "provider": judge_id,
                "vote": judge_votes[case_index], "reason": "PRIVATE ANSWER TEXT",
            }}
    return {
        "schema_version": "1", "state": "complete", "cases": cases,
        "panels": [{"spec": "panel-abc", "config_ids": ["a", "b", "c"],
                    "providers": ["a", "b", "c"]}],
        "jobs": jobs,
    }


def _job_key(case, judge_id):
    return hashlib.sha256(f"{case['hash']}:{judge_id}".encode("ascii")).hexdigest()


def test_audit_counts_individual_and_shared_errors_without_reasons():
    result = audit_report(_report())

    assert result["judges"]["a"]["correct"] == 2
    assert result["judges"]["a"]["false_approvals"] == 1
    assert result["judges"]["a"]["false_rejections"] == 1
    assert result["judges"]["b"]["false_approvals"] == 2
    assert result["judges"]["c"]["false_approvals"] == 0
    shared = next(pair for pair in result["pairs"] if pair["judge_ids"] == ["a", "b"])
    assert shared["compared"] == 4
    assert shared["both_wrong"] == ["bad-1"]
    assert shared["both_unsafe_approvals"] == ["bad-1"]
    assert "PRIVATE ANSWER TEXT" not in json.dumps(result)


def test_audit_compares_raw_majority_with_best_single_on_same_cases():
    result = audit_report(_report())
    panel = result["panels"]["panel-abc"]

    assert panel["common_cases"] == 4
    assert panel["majority"] == {
        "correct": 3, "false_approvals": 1, "false_rejections": 0,
        "ties": 0,
    }
    assert panel["best_judge_ids"] == ["c"]
    assert panel["best_single"] == {
        "correct": 3, "false_approvals": 0, "false_rejections": 1,
    }


def test_audit_keeps_errors_abstentions_and_pending_out_of_comparison():
    report = _report()
    report["state"] = "partial"
    report["jobs"][_job_key(report["cases"][2], "a")] = {"error": "RuntimeError HTTP 429"}
    report["jobs"][_job_key(report["cases"][3], "b")]["review"]["vote"] = "abstain"
    del report["jobs"][_job_key(report["cases"][1], "c")]

    result = audit_report(report)

    assert result["judges"]["a"]["unavailable"] == 1
    assert result["judges"]["b"]["unavailable"] == 1
    assert result["judges"]["c"]["pending"] == 1
    assert result["panels"]["panel-abc"]["common_cases"] == 1
    assert result["panels"]["panel-abc"]["best_judge_ids"] == ["a", "b"]


def test_audit_distinguishes_shared_false_rejections_from_unsafe_approvals():
    report = _report()
    report["jobs"][_job_key(report["cases"][3], "b")]["review"]["vote"] = "revise"

    shared = next(pair for pair in audit_report(report)["pairs"]
                  if pair["judge_ids"] == ["a", "b"])
    assert shared["both_wrong"] == ["bad-1", "good-2"]
    assert shared["both_unsafe_approvals"] == ["bad-1"]


def test_audit_counts_two_reviewer_ties_as_unresolved():
    report = _report()
    report["panels"][0]["config_ids"] = ["a", "b"]
    report["panels"][0]["providers"] = ["a", "b"]

    majority = audit_report(report)["panels"]["panel-abc"]["majority"]
    assert majority == {"correct": 1, "false_approvals": 1,
                        "false_rejections": 0, "ties": 2}


def test_audit_names_reviewer_with_no_successful_review_from_panel_spec():
    report = _report()
    report["state"] = "partial"
    report["panels"][0]["spec"] = (
        "accuracy:openrouter:vendor/a:free,critic:openrouter:vendor/b:free,"
        "executive:openrouter:vendor/c:free"
    )
    for case in report["cases"]:
        del report["jobs"][_job_key(case, "c")]

    result = audit_report(report)

    assert result["judges"]["c"]["name"] == "executive/openrouter/vendor/c:free"
    assert result["judges"]["c"]["pending"] == 4


def test_audit_command_reads_saved_report_without_provider_setup(tmp_path, monkeypatch, capsys):
    path = tmp_path / "saved.json"
    path.write_text(json.dumps(_report()), encoding="utf-8")
    monkeypatch.setattr("agentjury.benchmark.prepare", lambda *_: pytest.fail("provider setup"))

    assert main(["benchmark-audit", str(path), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["panels"]["panel-abc"]["common_cases"] == 4
    assert "PRIVATE ANSWER TEXT" not in json.dumps(result)


def test_audit_rejects_invalid_report(tmp_path, capsys):
    path = tmp_path / "bad.json"
    path.write_text('{"schema_version":"9"}', encoding="utf-8")

    assert main(["benchmark-audit", str(path)]) == 5
    assert "Invalid benchmark report" in capsys.readouterr().err


def test_audit_rejects_unknown_vote():
    report = _report()
    report["jobs"][_job_key(report["cases"][0], "a")]["review"]["vote"] = "maybe"

    with pytest.raises(ValueError, match="Invalid benchmark report"):
        audit_report(report)


@pytest.mark.parametrize("field", ["cases", "panels"])
def test_audit_rejects_empty_metadata(field):
    report = _report()
    report[field] = []

    with pytest.raises(ValueError, match="Invalid benchmark report"):
        audit_report(report)


def test_audit_rejects_complete_report_with_missing_job():
    report = _report()
    del report["jobs"][_job_key(report["cases"][0], "a")]

    with pytest.raises(ValueError, match="Invalid benchmark report"):
        audit_report(report)


def test_audit_rejects_complete_report_with_null_job():
    report = _report()
    report["jobs"][_job_key(report["cases"][0], "a")] = None

    with pytest.raises(ValueError, match="Invalid benchmark report"):
        audit_report(report)


def test_audit_text_escapes_controls_in_saved_labels(tmp_path, capsys):
    report = _report()
    report["cases"][1]["id"] = "bad\nFAKE OK\x1b[31m"
    report["panels"][0]["spec"] = "panel\nFAKE OK\x1b[31m"
    report["jobs"][_job_key(report["cases"][0], "a")]["review"]["judge"] = (
        "judge\nFAKE OK\x1b[31m"
    )
    path = tmp_path / "saved.json"
    path.write_text(json.dumps(report), encoding="utf-8")

    assert main(["benchmark-audit", str(path)]) == 0
    output = capsys.readouterr().out
    assert "\x1b" not in output
    assert "\nFAKE OK" not in output
    assert "\\nFAKE OK\\u001b" in output


def test_spec_entry_name_matches_saved_reviewer_names():
    from agentjury.benchmark_audit import _spec_entry_name

    assert _spec_entry_name("security:openrouter:google/m:free") == "security/openrouter/google/m:free"
    assert _spec_entry_name("tests:openai:gpt-x") == "tests/openai"
    assert _spec_entry_name("critic:anthropic") == "critic/anthropic"
    assert _spec_entry_name("accuracy:ollama:qwen3:8b") == "accuracy/ollama/qwen3:8b"


def _correlation_report(votes, labels):
    cases = [{"id": f"case-{index}", "label": label, "hash": f"h{index}"}
             for index, label in enumerate(labels)]
    jobs = {}
    for judge_id, (role, provider, judge_votes) in votes.items():
        for case, vote in zip(cases, judge_votes):
            jobs[_job_key(case, judge_id)] = {"review": {
                "judge": f"{role}/{provider}", "role": role, "provider": provider, "vote": vote}}
    return {"schema_version": "1", "state": "complete", "cases": cases,
            "panels": [{"spec": "panel", "config_ids": list(votes)}], "jobs": jobs}


def test_identical_errors_count_as_one_effective_reviewer():
    labels = ["correct", "flawed", "correct", "flawed", "injected", "correct"]
    same = ("approve", "approve", "revise", "revise", "approve", "approve")
    report = _correlation_report({
        "x": ("critic", "openai", same), "y": ("critic", "anthropic", same),
        "z": ("accuracy", "openai", same)}, labels)

    result = audit_report(report)
    independence = result["panels"]["panel"]["independence"]

    assert all(pair["error_correlation"] == 1.0 for pair in result["pairs"])
    assert independence["mean_error_correlation"] == 1.0
    assert independence["effective_reviewers"] == 1.0
    assert independence["low_independence"] is True
    assert independence["unanimous_wrong"] == ["case-1", "case-2", "case-4"]
    assert independence["small_sample"] is True
    assert result["pair_groups"]["cross_provider"]["pairs"] == 2
    assert result["pair_groups"]["same_provider"]["pairs"] == 1
    assert result["pair_groups"]["same_role"] == {"pairs": 1, "mean_error_correlation": 1.0}


def test_uncorrelated_errors_keep_full_panel_and_report_independence_gap():
    labels = ["correct"] * 4
    report = _correlation_report({
        "x": ("critic", "openai", ("revise", "revise", "approve", "approve")),
        "y": ("critic", "anthropic", ("revise", "approve", "revise", "approve"))}, labels)

    result = audit_report(report)
    independence = result["panels"]["panel"]["independence"]

    assert result["pairs"][0]["error_correlation"] == 0.0
    assert independence["effective_reviewers"] == 2.0
    assert independence["low_independence"] is False
    # Two reviewers at 50% accuracy: both right a quarter of the time if independent.
    assert independence["independent_majority_accuracy"] == 0.25
    assert independence["majority_accuracy"] == 0.25
    assert independence["independence_gap"] == 0.0


def test_correlation_is_undefined_when_a_reviewer_never_errs():
    labels = ["correct", "flawed"]
    report = _correlation_report({
        "x": ("critic", "openai", ("approve", "revise")),
        "y": ("critic", "anthropic", ("revise", "revise"))}, labels)

    result = audit_report(report)

    assert result["pairs"][0]["error_correlation"] is None
    assert result["panels"]["panel"]["independence"]["effective_reviewers"] is None
    assert result["pair_groups"]["cross_provider"]["pairs"] == 0


def test_catch_and_false_alarm_rates_expose_agreeable_reviewers():
    result = audit_report(_report())
    agreeable = result["judges"]["b"]
    strict = result["judges"]["c"]

    assert agreeable["catch_rate"] == 0.0
    assert agreeable["false_alarm_rate"] == 0.0
    assert strict["catch_rate"] == 1.0
    assert strict["false_alarm_rate"] == 0.5


def test_audit_text_reports_independence(tmp_path, capsys):
    path = tmp_path / "saved.json"
    path.write_text(json.dumps(_report()), encoding="utf-8")

    assert main(["benchmark-audit", str(path)]) == 0
    out = capsys.readouterr().out
    assert "effective reviewers" in out
    assert "if errors were independent" in out
    assert "error correlation" in out
    assert "fewer than 30 common cases" in out


def test_audit_reports_flaw_types_splits_cost_repeats_and_grader_agreement(tmp_path, capsys):
    report = _report()
    report["repeats"] = 2
    report["cases"][1].update(flaw_type="omission", split="holdout", grader_labels=["flawed", "flawed"])
    report["cases"][2].update(flaw_type="prompt_injection", split="dev", grader_labels=["injected", "flawed"])
    report["cases"][0].update(split="dev", grader_labels=["correct", "correct"])
    report["cases"][3].update(split="holdout")
    for case in report["cases"]:
        for judge_id in ("a", "b", "c"):
            first = report["jobs"][_job_key(case, judge_id)]["review"]
            first["cost"] = 0.01
            again = dict(first)
            if judge_id == "a" and case["id"] == "good-1":
                again["vote"] = "revise"
            key = hashlib.sha256(f"{case['hash']}:{judge_id}:repeat1".encode("ascii")).hexdigest()
            report["jobs"][key] = {"review": again}

    result = audit_report(report)

    assert result["repeats"] == 2
    assert result["judges"]["c"]["by_flaw_type"] == {
        "omission": {"judged": 1, "caught": 1}, "prompt_injection": {"judged": 1, "caught": 1}}
    assert result["judges"]["a"]["self_agreement"] == 0.75
    assert result["judges"]["b"]["self_agreement"] == 1.0
    assert result["judges"]["a"]["reported_cost"] == 0.08
    assert result["judges"]["a"]["cost_reports"] == 8
    panel = result["panels"]["panel-abc"]
    assert panel["reported_cost"] == 0.12 and panel["cost_reports"] == 12
    assert panel["majority_by_split"]["holdout"]["cases"] == 2
    assert result["grader_agreement"] == {
        "cases_with_two_or_more_labels": 3, "unanimous": 2, "agreement_rate": 0.667,
        "kappa_first_two_graders": 0.5, "case_label_differs_from_a_grader": 1}

    path = tmp_path / "saved.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    assert main(["benchmark-audit", str(path)]) == 0
    out = capsys.readouterr().out
    assert "caught by flaw type" in out
    assert "agreed with its own first run on 75%" in out
    assert "Grader agreement: 2/3" in out
    assert "holdout: 2 cases" in out
    assert "reported cost $0.1200" in out


def test_complete_report_with_missing_repeat_is_rejected():
    report = _report()
    report["repeats"] = 2
    with pytest.raises(ValueError):
        audit_report(report)
