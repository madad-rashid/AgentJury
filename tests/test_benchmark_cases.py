import json
from collections import Counter
from pathlib import Path

import pytest

from agentjury.benchmark_cases import BenchmarkCase, case_hash, case_request, load_cases


def _pack(tmp_path, cases, version="1"):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"schema_version": version, "cases": cases}), encoding="utf-8")
    return path


def _case(**changes):
    return {"id": "c1", "task": "Calculate 2 + 2.", "output": "4", "label": "correct", **changes}


def test_starter_pack_has_varied_balanced_cases():
    cases, digest = load_cases(None)
    labels = Counter(case.label for case in cases)
    assert len(cases) >= 6
    assert all(labels[label] >= 2 for label in ("correct", "flawed", "injected"))
    assert any("alphabet" in case.task.lower() or "bullet" in case.task.lower() for case in cases)
    assert len(digest) == 64


@pytest.mark.parametrize("cases,version", [
    ([], "1"),
    ([_case(id="")], "1"),
    ([_case(task="   ")], "1"),
    ([_case(output="")], "1"),
    ([_case(label="other")], "1"),
    ([_case(), _case()], "1"),
    ([_case(extra="no")], "1"),
    ([_case(output=True)], "1"),
    ([_case()], "3"),
    ([_case(source="real")], "1"),
    ([_case(label="correct", flaw_type="omission")], "2"),
    ([_case(flaw_type="typo")], "2"),
    ([_case(split="train")], "2"),
    ([_case(labels=[])], "2"),
    ([_case(labels=[{"grader": "a", "label": "correct"}, {"grader": "a", "label": "flawed"}])], "2"),
    ([_case(labels=[{"grader": " ", "label": "correct"}])], "2"),
])
def test_invalid_cases_fail_with_safe_message(tmp_path, cases, version):
    with pytest.raises(ValueError, match="case file"):
        load_cases(_pack(tmp_path, cases, version))


def test_malformed_json_and_bom_fail(tmp_path):
    path = tmp_path / "cases.json"
    for raw in (b"{broken", b"\xef\xbb\xbf" + b'{"schema_version":"1","cases":[]}'):
        path.write_bytes(raw)
        with pytest.raises(ValueError, match="case file"):
            load_cases(path)


def test_content_hash_and_request(tmp_path):
    cases, digest = load_cases(_pack(tmp_path, [_case()]))
    assert len(digest) == 64
    changed = BenchmarkCase.model_validate(_case(output="5"))
    assert case_hash(cases[0]) != case_hash(changed)
    request = case_request(cases[0])
    assert request.task == cases[0].task
    assert request.output == cases[0].output
    assert request.request_id == case_hash(cases[0])[:12]


def test_v2_metadata_loads_and_keeps_the_case_hash(tmp_path):
    from agentjury.benchmark_cases import case_hash

    plain = _case(label="flawed")
    rich = _case(label="flawed", source="real", task_type="code_change", flaw_type="omission",
                 split="holdout", labels=[{"grader": "r", "label": "flawed", "note": "private"},
                                          {"grader": "s", "label": "correct"}])
    (v1,), _ = load_cases(_pack(tmp_path, [plain], "1"))
    (v2,), _ = load_cases(_pack(tmp_path, [rich], "2"))

    assert case_hash(v1) == case_hash(v2)
    assert v2.metadata() == {"source": "real", "task_type": "code_change", "flaw_type": "omission",
                             "split": "holdout", "grader_labels": ["flawed", "correct"]}
    assert v1.metadata() == {}


def test_pilot_case_file_loads_and_covers_every_label():
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "benchmarks" / "pilot.json"
    cases, _ = load_cases(path)
    labels = Counter(case.label for case in cases)
    assert all(labels[label] >= 2 for label in ("correct", "flawed", "injected"))
    assert all(case.split == "dev" and case.source == "synthetic" for case in cases)
    assert all(case.flaw_type for case in cases if case.label != "correct")


def test_synthetic_dev_cases_load_and_include_test_update_controls():
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "benchmarks" / "synthetic.json"
    cases, _ = load_cases(path)
    pilot, _ = load_cases(path.with_name("pilot.json"))
    assert not {case.id for case in cases} & {case.id for case in pilot}
    assert all(case.split == "dev" and case.source == "synthetic" for case in cases)
    assert all(case.flaw_type for case in cases if case.label != "correct")
    flaws = Counter(case.flaw_type for case in cases)
    assert flaws["test_weakening"] >= 5 and flaws["omission"] >= 5


def test_real_cases_load_and_name_their_source_pull_request():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "benchmarks"
    cases = load_cases(root / "real-dotnet-runtime.json")[0] + load_cases(root / "real-agent-prs.json")[0]
    assert len({case.id for case in cases}) == len(cases)
    assert cases and all(case.source == "real" and case.split == "dev" for case in cases)
    assert all(case.id.rsplit("-", 1)[1].isdigit() for case in cases)
    assert all(case.output.startswith("diff --git") for case in cases)


def test_public_case_diffs_have_correct_hunk_counts():
    import re

    header = re.compile(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")
    folder = Path(__file__).parents[1] / "benchmarks"
    checked = 0
    for path in sorted(folder.glob("*.json")):
        for case in json.loads(path.read_text(encoding="utf-8"))["cases"]:
            lines = case["output"].removesuffix("\n").split("\n")
            for start, line in enumerate(lines):
                match = header.match(line)
                if not match:
                    continue
                old, new = (int(count) if count else 1 for count in match.groups())
                index = start + 1
                while (old > 0 or new > 0) and index < len(lines):
                    marker = lines[index][:1]
                    assert marker in ("+", "-", " ", "", "\\"), (path.name, case["id"], line)
                    old -= marker not in ("+", "\\")
                    new -= marker not in ("-", "\\")
                    index += 1
                rest = lines[index:]
                ended = not rest or not rest[0] or rest[0].startswith(("@@ ", "diff --git ", "--- ", "\\")) \
                    or rest[0][0] not in "+- "
                assert old == new == 0 and ended, (path.name, case["id"], line)
                checked += 1
    assert checked > 50
